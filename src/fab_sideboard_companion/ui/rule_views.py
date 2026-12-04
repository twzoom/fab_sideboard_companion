"""Pure builders for the Rules tab (no Streamlit): list rows, the editor draft.

``services`` reads the library and calls these. A ``RuleDraft`` holds plain UI
values (a card picked or not, counts, booleans), converts to and from a
general ``Rule`` (``draft_from_rule``, ``build_rule``) and says what is wrong
in readable lines, never raw pydantic text. Every action and every card row of
a concrete swap has a ``uid`` that never changes when things are moved or
removed (plan 5 keys its widgets by it).
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, assert_never

from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import SUPERTYPES
from fab_sideboard_companion.domain.enums import EquipZone
from fab_sideboard_companion.domain.loadout import is_loadout_item, is_zoneless_modular
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_NAME_LENGTH,
    AddCut,
    CardCount,
    ConcreteSwap,
    Condition,
    HandsChange,
    HeroScope,
    ModularChange,
    Rule,
    TagSwap,
    ZoneChange,
    rule_order,
)
from fab_sideboard_companion.domain.tags import CORE, TURN_ORDER_TAGS
from fab_sideboard_companion.domain.targets import named_by, parse_target
from fab_sideboard_companion.engine.matching import applies, rule_label
from fab_sideboard_companion.ui import tag_views
from fab_sideboard_companion.ui.markup import label

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from pydantic_core import ErrorDetails

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.domain.tags import DeckTags

NOT_IN_DECKLIST = " (not in the decklist)"

KIND_CONCRETE = "concrete_swap"
KIND_TAG = "tag_swap"
KIND_ADD_CUT = "add_cut"
KIND_ZONE = "zone_change"
KIND_HANDS = "hands_change"
KIND_MODULAR = "modular_change"
KIND_TITLES = {
    KIND_CONCRETE: "Concrete swap",
    KIND_TAG: "Tag swap",
    KIND_ADD_CUT: "Add or cut",
    KIND_ZONE: "Equipment zone",
    KIND_HANDS: "Hands",
    KIND_MODULAR: "Modular equipment",
}
"""Every action kind and how the editor names it."""


# --- The list --------------------------------------------------------------------


@dataclass(frozen=True)
class RuleRowView:
    """One general rule of the list."""

    rule_id: str
    title: str
    caption: str | None
    """The action summary under a named rule's title; ``None`` when unnamed."""
    condition: str
    matches: str


def display_name(slug: str) -> str:
    """Return a class or talent slug as shown ("wizard" is "Wizard")."""
    return slug.replace("-", " ").title()


def condition_text(condition: Condition) -> str:
    """Return "vs. aggro or Wizard": tags as typed, then classes and talents."""
    parts = sorted(condition.opponent_tags) + [
        display_name(slug) for slug in sorted(condition.classes_talents)
    ]
    return "vs. " + " or ".join(parts)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def target_count_text(
    opponent_tags: Collection[str],
    classes_talents: Collection[str],
    matchup_heroes: Collection[CardKey],
) -> str:
    """Return " · N class/tag matchup(s)" for the targets a condition names.

    ``matchup_heroes`` are the opponents with a matchup; "" when none of their
    targets is named.
    """
    targets = (parse_target(key.name) for key in set(matchup_heroes))
    count = sum(
        1
        for target in targets
        if target is not None
        and named_by(
            target,
            opponent_tags=frozenset(opponent_tags),
            classes_talents=frozenset(classes_talents),
        )
    )
    if not count:
        return ""
    return f" · {_plural(count, 'class/tag matchup', 'class/tag matchups')}"


def rule_rows(
    rules: Iterable[Rule],
    tags: DeckTags,
    heroes: Iterable[Card],
    matchup_heroes: Collection[CardKey],
) -> list[RuleRowView]:
    """Return the general rules in ``rule_order`` as list rows.

    ``heroes`` are the heroes legal in the deck's format; a rule "matches" the
    ones it applies to (``engine.matching.applies``), "with a matchup" the ones
    among them that have a stored matchup.
    """
    hero_list = list(heroes)
    rows = []
    for rule in sorted((r for r in rules if r.hero is None), key=rule_order):
        matched = [
            hero.key
            for hero in hero_list
            if applies(rule, hero.key, tags.opponent_tags(hero.key), hero)
        ]
        with_matchup = sum(1 for key in matched if key in matchup_heroes)
        targeted = ""
        if rule.condition is not None:
            targeted = target_count_text(
                rule.condition.opponent_tags,
                rule.condition.classes_talents,
                matchup_heroes,
            )
        caption = rule_label(rule.replace(name=None)) if rule.name else None
        condition = "" if rule.condition is None else condition_text(rule.condition)
        rows.append(
            RuleRowView(
                rule_id=rule.id,
                title=rule_label(rule),
                caption=caption,
                condition=condition,
                matches=(
                    f"matches {_plural(len(matched), 'hero', 'heroes')}, "
                    f"{with_matchup} with a matchup{targeted}"
                ),
            )
        )
    return rows


# --- The draft ---------------------------------------------------------------------


@dataclass(frozen=True)
class SwapRow:
    """One card row of a concrete swap side."""

    uid: int
    key: CardKey | None = None
    count: int = 1


@dataclass(frozen=True)
class ConcreteSwapDraft:
    """Cut ``outs``, bring in ``ins``."""

    uid: int
    outs: tuple[SwapRow, ...] = ()
    ins: tuple[SwapRow, ...] = ()
    kind: str = KIND_CONCRETE


@dataclass(frozen=True)
class TagSwapDraft:
    """Cut and add tagged cards (``None``: not picked yet)."""

    uid: int
    cut_tag: str | None = None
    add_tag: str | None = None
    count: int = 1
    concentrate: bool = False
    kind: str = KIND_TAG


@dataclass(frozen=True)
class AddCutDraft:
    """Add or cut ``copies`` of one card."""

    uid: int
    key: CardKey | None = None
    add: bool = True
    copies: int = 1
    kind: str = KIND_ADD_CUT


@dataclass(frozen=True)
class ZoneDraft:
    """Equip ``item`` in ``zone``; ``None`` leaves the zone empty."""

    uid: int
    zone: EquipZone = EquipZone.HEAD
    item: CardKey | None = None
    kind: str = KIND_ZONE


@dataclass(frozen=True)
class HandsDraft:
    """The whole hands setup; both ``None`` means no weapon."""

    uid: int
    hand1: CardKey | None = None
    hand2: CardKey | None = None
    kind: str = KIND_HANDS


@dataclass(frozen=True)
class ModularDraft:
    """Wear or remove ``count`` copies of a zone-less modular item."""

    uid: int
    item: CardKey | None = None
    wear: bool = True
    count: int = 1
    kind: str = KIND_MODULAR


type ActionDraft = (
    ConcreteSwapDraft
    | TagSwapDraft
    | AddCutDraft
    | ZoneDraft
    | HandsDraft
    | ModularDraft
)


@dataclass(frozen=True)
class RuleDraft:
    """Everything the editor holds for one general rule."""

    name: str = ""
    opponent_tags: tuple[str, ...] = ()
    classes_talents: tuple[str, ...] = ()
    actions: tuple[ActionDraft, ...] = ()
    next_uid: int = 1
    """The next unused uid (actions and swap rows share one counter)."""


def new_draft() -> RuleDraft:
    """Return an empty draft (a new rule)."""
    return RuleDraft()


def _rows(
    draft: RuleDraft, counts: Iterable[CardCount]
) -> tuple[RuleDraft, tuple[SwapRow, ...]]:
    rows = []
    for entry in counts:
        rows.append(SwapRow(draft.next_uid, entry.key, entry.count))
        draft = replace(draft, next_uid=draft.next_uid + 1)
    return draft, tuple(rows)


def _action_draft(draft: RuleDraft, action: Action) -> tuple[RuleDraft, ActionDraft]:
    uid = draft.next_uid
    draft = replace(draft, next_uid=uid + 1)
    match action:
        case ConcreteSwap():
            draft, outs = _rows(draft, action.outs)
            draft, ins = _rows(draft, action.ins)
            return draft, ConcreteSwapDraft(uid, outs, ins)
        case TagSwap():
            return draft, TagSwapDraft(
                uid, action.cut_tag, action.add_tag, action.count, action.concentrate
            )
        case AddCut():
            return draft, AddCutDraft(
                uid, action.key, action.delta > 0, abs(action.delta)
            )
        case ZoneChange():
            return draft, ZoneDraft(uid, action.zone, action.item)
        case HandsChange():
            first = action.items[0] if action.items else None
            second = action.items[1] if len(action.items) > 1 else None
            return draft, HandsDraft(uid, first, second)
        case ModularChange():
            return draft, ModularDraft(uid, action.item, action.wear, action.count)
        case _:
            assert_never(action)


def draft_from_rule(rule: Rule) -> RuleDraft:
    """Return the draft of a general rule (the editor's start for an edit)."""
    condition = rule.condition
    draft = RuleDraft(
        name=rule.name or "",
        opponent_tags=()
        if condition is None
        else tuple(sorted(condition.opponent_tags)),
        classes_talents=()
        if condition is None
        else tuple(sorted(condition.classes_talents)),
    )
    actions = []
    for action in rule.actions:
        draft, made = _action_draft(draft, action)
        actions.append(made)
    return replace(draft, actions=tuple(actions))


def draft_from_actions(actions: Iterable[Action]) -> RuleDraft:
    """Return the draft of a new rule that starts with ``actions``."""
    draft = RuleDraft()
    made = []
    for action in actions:
        draft, one = _action_draft(draft, action)
        made.append(one)
    return replace(draft, actions=tuple(made))


def add_action(draft: RuleDraft, kind: str) -> RuleDraft:
    """Return the draft with an empty action of ``kind`` at the end."""
    uid = draft.next_uid
    made: ActionDraft
    match kind:
        case "concrete_swap":
            made = ConcreteSwapDraft(uid)
        case "tag_swap":
            made = TagSwapDraft(uid)
        case "add_cut":
            made = AddCutDraft(uid)
        case "zone_change":
            made = ZoneDraft(uid)
        case "hands_change":
            made = HandsDraft(uid)
        case "modular_change":
            made = ModularDraft(uid)
        case _:
            msg = f"Unknown action kind {kind!r}"
            raise ValueError(msg)
    return replace(draft, actions=(*draft.actions, made), next_uid=uid + 1)


def _index(draft: RuleDraft, uid: int) -> int:
    for index, action in enumerate(draft.actions):
        if action.uid == uid:
            return index
    msg = f"The draft has no action {uid}"
    raise ValueError(msg)


def remove_action(draft: RuleDraft, uid: int) -> RuleDraft:
    """Return the draft without action ``uid``; the others keep their uids."""
    index = _index(draft, uid)
    return replace(draft, actions=draft.actions[:index] + draft.actions[index + 1 :])


def move_action(draft: RuleDraft, uid: int, step: int) -> RuleDraft:
    """Return the draft with action ``uid`` moved by ``step`` (-1 up, 1 down).

    A move past either end changes nothing.
    """
    index = _index(draft, uid)
    target = index + step
    if not 0 <= target < len(draft.actions):
        return draft
    actions = list(draft.actions)
    actions[index], actions[target] = actions[target], actions[index]
    return replace(draft, actions=tuple(actions))


def replace_action(draft: RuleDraft, action: ActionDraft) -> RuleDraft:
    """Return the draft with the action of the same ``uid`` replaced."""
    index = _index(draft, action.uid)
    actions = list(draft.actions)
    actions[index] = action
    return replace(draft, actions=tuple(actions))


def _swap(draft: RuleDraft, uid: int) -> ConcreteSwapDraft:
    action = draft.actions[_index(draft, uid)]
    if not isinstance(action, ConcreteSwapDraft):
        msg = f"Action {uid} is not a concrete swap"
        raise TypeError(msg)
    return action


def add_swap_row(draft: RuleDraft, uid: int, *, outs: bool) -> RuleDraft:
    """Return the draft with an empty card row added to a swap's side."""
    swap = _swap(draft, uid)
    row = SwapRow(draft.next_uid)
    side = (*(swap.outs if outs else swap.ins), row)
    changed = replace(swap, outs=side) if outs else replace(swap, ins=side)
    return replace_action(replace(draft, next_uid=draft.next_uid + 1), changed)


def remove_swap_row(draft: RuleDraft, uid: int, row_uid: int) -> RuleDraft:
    """Return the draft without swap row ``row_uid`` (either side)."""
    swap = _swap(draft, uid)
    changed = replace(
        swap,
        outs=tuple(r for r in swap.outs if r.uid != row_uid),
        ins=tuple(r for r in swap.ins if r.uid != row_uid),
    )
    return replace_action(draft, changed)


def move_swap_row(draft: RuleDraft, uid: int, row_uid: int, step: int) -> RuleDraft:
    """Return the draft with a swap row moved within its side."""
    swap = _swap(draft, uid)

    def moved(side: tuple[SwapRow, ...]) -> tuple[SwapRow, ...]:
        found = [i for i, r in enumerate(side) if r.uid == row_uid]
        if not found or not 0 <= found[0] + step < len(side):
            return side
        rows = list(side)
        rows[found[0]], rows[found[0] + step] = rows[found[0] + step], rows[found[0]]
        return tuple(rows)

    return replace_action(
        draft, replace(swap, outs=moved(swap.outs), ins=moved(swap.ins))
    )


@dataclass(frozen=True)
class EditorState:
    """The open rule editor: which rule (``None``: a new one) and its working copy.

    ``counter`` is part of every widget key, so a reopened editor starts from
    the stored rule and never from an earlier editor's widget values.
    """

    rule_id: str | None
    draft: RuleDraft
    counter: int
    errors: tuple[str, ...] = ()
    plan: PlanKey | None = None
    """The plan of a hero-rule editor (matchup page); ``None`` on the Rules tab."""

    @property
    def hero(self) -> str | None:
        """The hero name of a hero-rule editor."""
        return None if self.plan is None else self.plan.hero.name


def impact_text(matchups: Sequence[str], pairs: int) -> str:
    """Return the delete dialog's sentence about what goes with the rule."""
    sentence = "It is removed from every matchup"
    if matchups:
        sentence += f", including {len(matchups)} where it is switched off"
    if pairs:
        what = (
            "1 acknowledged stacking warning goes"
            if pairs == 1
            else f"{pairs} acknowledged stacking warnings go"
        )
        sentence += f", and {what} with it"
    return sentence + ". This can't be undone."


def plan_names(plans: Iterable[PlanKey]) -> str:
    """Return the plans of one hero by variant name, "Matchup" for the plain one."""
    return ", ".join(plan.suffix or "Matchup" for plan in plans)


def hero_impact_text(
    pairs: int, on_in: Sequence[PlanKey] | None = None, opponent: str = "the hero"
) -> str:
    """Return the delete dialog's sentence for a rule of one opponent's matchup.

    ``on_in`` are the plans that have the rule on, ``None`` for an opponent with
    a single plain matchup. ``opponent`` is what the sentence calls it.
    """
    if on_in is None:
        sentence = "It is removed from this matchup"
    elif on_in:
        names = label(plan_names(on_in))
        sentence = f"It is removed from every plan against {opponent} (on in: {names})"
    else:
        sentence = f"It is removed from every plan against {opponent} (on in none)"
    if pairs:
        what = (
            "1 acknowledged stacking warning goes"
            if pairs == 1
            else f"{pairs} acknowledged stacking warnings go"
        )
        sentence += f", and {what} with it"
    return sentence + ". This can't be undone."


# --- Building a rule ---------------------------------------------------------------


_BOUND_TYPES = frozenset(
    {"greater_than_equal", "greater_than", "less_than_equal", "less_than"}
)
_FIELD_NAMES = {"delta": "copies"}
"""Domain fields the editor shows under another name."""


def _problem_line(item: ErrorDetails) -> str:
    """Return one readable line for a pydantic error (never its raw text)."""
    kind = item["type"]
    if kind == "value_error":
        return item["msg"].removeprefix("Value error, ")
    names = [part for part in item["loc"] if isinstance(part, str)]
    field = next((n for n in reversed(names) if n != "kind"), "value")
    field = _FIELD_NAMES.get(field, field)
    if kind in _BOUND_TYPES:
        return f"{field} must be between 1 and {MAX_COUNT}."
    if kind == "too_long":
        return f"{field} has too many entries."
    return f"{field} is not valid."


def _problems(error: ValidationError) -> list[str]:
    return [_problem_line(item) for item in error.errors()]


def _swap_side(rows: Sequence[SwapRow]) -> tuple[CardCount, ...] | None:
    if any(row.key is None for row in rows):
        return None
    return tuple(CardCount(key=row.key, count=row.count) for row in rows if row.key)


def _build_swap(action: ConcreteSwapDraft) -> tuple[Action | None, list[str]]:
    outs, ins = _swap_side(action.outs), _swap_side(action.ins)
    if outs is None or ins is None:
        return None, ["pick a card for every row."]
    if not outs and not ins:
        return None, ["add at least one card to cut or bring in."]
    return ConcreteSwap(outs=outs, ins=ins), []


def _build_tag_swap(action: TagSwapDraft) -> tuple[Action | None, list[str]]:
    if not action.cut_tag or not action.add_tag:
        return None, ["pick the cut tag and the add tag."]
    swap = TagSwap(
        cut_tag=action.cut_tag,
        add_tag=action.add_tag,
        count=action.count,
        concentrate=action.concentrate,
    )
    return swap, []


def _build_add_cut(action: AddCutDraft) -> tuple[Action | None, list[str]]:
    if action.key is None:
        return None, ["pick a card."]
    if not 1 <= action.copies <= MAX_COUNT:
        return None, [f"copies must be between 1 and {MAX_COUNT}."]
    delta = action.copies if action.add else -action.copies
    return AddCut(key=action.key, delta=delta), []


def _build_modular(action: ModularDraft) -> tuple[Action | None, list[str]]:
    if action.item is None:
        return None, ["pick an item."]
    change = ModularChange(item=action.item, wear=action.wear, count=action.count)
    return change, []


def _build_action(action: ActionDraft) -> tuple[Action | None, list[str]]:
    """Return the domain action, or the problems that stop it."""
    match action:
        case ConcreteSwapDraft():
            return _build_swap(action)
        case TagSwapDraft():
            return _build_tag_swap(action)
        case AddCutDraft():
            return _build_add_cut(action)
        case ZoneDraft():
            return ZoneChange(zone=action.zone, item=action.item), []
        case HandsDraft():
            items = tuple(k for k in (action.hand1, action.hand2) if k is not None)
            return HandsChange(items=items), []
        case ModularDraft():
            return _build_modular(action)
        case _:
            assert_never(action)


def _name_problem(name: str) -> str | None:
    if len(name.strip()) > MAX_NAME_LENGTH:
        return f"The name has at most {MAX_NAME_LENGTH} characters."
    return None


def build_rule(
    draft: RuleDraft, *, rule_id: str, priority: int, hero: CardKey | None = None
) -> Rule | tuple[str, ...]:
    """Return the rule of ``draft``, or readable messages.

    Without ``hero`` it is a general rule (a condition is required); with one it
    is that hero's rule: no condition, the draft's condition fields are ignored.
    A blank name means no name. Messages name the action by number and kind.
    """
    messages: list[str] = []
    problem = _name_problem(draft.name)
    if problem:
        messages.append(problem)
    if hero is None and not draft.opponent_tags and not draft.classes_talents:
        messages.append("Add an opponent tag or a class or talent.")
    if not draft.actions:
        messages.append("Add at least one action.")
    built: list[Action] = []
    for number, action in enumerate(draft.actions, start=1):
        head = f"Action {number} ({KIND_TITLES[action.kind]}): "
        try:
            made, found = _build_action(action)
        except ValidationError as error:
            messages.extend(head + line for line in _problems(error))
            continue
        messages.extend(head + line for line in found)
        if made is not None:
            built.append(made)
    if messages:
        return tuple(messages)
    try:
        condition = (
            None
            if hero is not None
            else Condition(
                opponent_tags=frozenset(draft.opponent_tags),
                classes_talents=frozenset(draft.classes_talents),
            )
        )
        return Rule(
            id=rule_id,
            name=draft.name.strip() or None,
            scope=GENERAL if hero is None else HeroScope(hero=hero),
            condition=condition,
            actions=tuple(built),
            priority=priority,
        )
    except ValidationError as error:
        return tuple(_problems(error))


def matched_heroes(
    draft: RuleDraft, tags: DeckTags, heroes: Iterable[Card]
) -> tuple[str, ...]:
    """Return the names of the legal heroes the draft's condition matches.

    An empty condition (or an unknown class or talent) matches none.
    """
    try:
        condition = Condition(
            opponent_tags=frozenset(draft.opponent_tags),
            classes_talents=frozenset(draft.classes_talents),
        )
    except ValidationError:
        return ()
    return tuple(
        sorted(
            hero.key.name
            for hero in heroes
            if condition.matches(
                opponent_tags=tags.opponent_tags(hero.key),
                supertypes=hero.supertypes,
                essence=hero.essence,
            )
        )
    )


# --- Choice lists ---------------------------------------------------------------------


@dataclass(frozen=True)
class CardOption:
    """One card the editor offers; ``label`` says "(not in the decklist)" if so."""

    key: CardKey
    label: str


@dataclass(frozen=True)
class EditorOptions:
    """Every choice list of the editor (Board G), from the current decklist."""

    cut_cards: tuple[CardOption, ...]
    """Main-deck cards (concrete swap, cut side)."""
    add_cards: tuple[CardOption, ...]
    """Sideboard cards (concrete swap, bring-in side)."""
    deck_cards: tuple[CardOption, ...]
    """Every deck card (add or cut)."""
    tags: tuple[str, ...]
    """Tags a deck card has, plus those the stored rule names."""
    cut_tags: tuple[str, ...]
    """``tags`` without ``core``."""
    opponent_tags: tuple[str, ...]
    classes_talents: tuple[str, ...]
    zone_items: dict[EquipZone, tuple[CardOption, ...]]
    hands_items: tuple[CardOption, ...]
    modular_items: tuple[CardOption, ...]


def _options(
    keys: Iterable[CardKey], extra: Iterable[CardKey], present: Collection[CardKey]
) -> tuple[CardOption, ...]:
    """Return options for ``keys`` plus the stored rule's ``extra`` missing ones."""
    found = sorted(set(keys))
    options = [CardOption(key, str(key)) for key in found]
    for key in sorted(set(extra) - set(found)):
        suffix = "" if key in present else NOT_IN_DECKLIST
        options.append(CardOption(key, str(key) + suffix))
    return tuple(options)


def _named_by(action: Action, named: dict[str, list[CardKey]]) -> None:
    """Add the cards ``action`` names to the lists they belong to."""
    match action:
        case ConcreteSwap():
            named["outs"].extend(action.out_counts)
            named["ins"].extend(action.in_counts)
        case AddCut():
            named["cards"].append(action.key)
        case ZoneChange():
            if action.item is not None:
                named[action.zone.value].append(action.item)
        case HandsChange():
            named["hands"].extend(action.items)
        case ModularChange():
            named["modular"].append(action.item)
        case TagSwap():
            pass
        case _:
            assert_never(action)


def _rule_cards(rule: Rule | None) -> dict[str, list[CardKey]]:
    """Return the cards a stored rule names, by the list they belong to."""
    named: dict[str, list[CardKey]] = {
        name: [] for name in ("outs", "ins", "cards", "hands", "modular")
    }
    for zone in EquipZone:
        named[zone.value] = []
    for action in () if rule is None else rule.actions:
        _named_by(action, named)
    return named


def _rule_tags(rule: Rule | None) -> tuple[list[str], list[str]]:
    cut, add = [], []
    if rule is not None:
        for action in rule.actions:
            if isinstance(action, TagSwap):
                cut.append(action.cut_tag)
                add.append(action.add_tag)
    return cut, add


def editor_options(
    decklist: DeckList,
    cards: CardDatabase,
    tags: DeckTags,
    rule: Rule | None,
    targeted: frozenset[str] = frozenset(),
) -> EditorOptions:
    """Return the editor's choice lists.

    ``tags`` is the deck's tags with rankings synced to ``decklist`` (every tag
    a deck card has has a ranking). A card or tag the stored ``rule`` names
    that the lists lack stays selectable; a card the decklist lacks entirely
    is labeled "(not in the decklist)".
    """
    named = _rule_cards(rule)
    main, side = set(decklist.main), set(decklist.side_cards)
    present = decklist.card_keys
    loadout = sorted(set(decklist.default_loadout) | set(decklist.side_equipment))
    items = [
        card for card in (cards.get(key) for key in loadout) if is_loadout_item(card)
    ]
    zones = {
        zone: _options(
            (c.key for c in items if c.hand_use is None and c.equip_zone is zone),
            named[zone.value],
            present,
        )
        for zone in EquipZone
    }
    cut_named, add_named = _rule_tags(rule)
    ranked = [option.tag for option in tag_views.ranking_options(tags)]
    extra = sorted((set(cut_named) | set(add_named)) - set(ranked))
    all_tags = [*ranked, *extra]
    opponent_names = set(tags.opponent_tag_names) | set(TURN_ORDER_TAGS) | targeted
    if rule is not None and rule.condition is not None:
        opponent_names |= rule.condition.opponent_tags
    return EditorOptions(
        cut_cards=_options(main, named["outs"], present),
        add_cards=_options(side, named["ins"], present),
        deck_cards=_options(main | side, named["cards"], present),
        tags=tuple(all_tags),
        cut_tags=tuple(t for t in all_tags if t.casefold() != CORE),
        opponent_tags=tuple(sorted(opponent_names, key=lambda n: (n.casefold(), n))),
        classes_talents=tuple(sorted(SUPERTYPES)),
        zone_items=zones,
        hands_items=_options(
            (c.key for c in items if c.hand_use is not None),
            named["hands"],
            present,
        ),
        modular_items=_options(
            (c.key for c in items if is_zoneless_modular(c)),
            named["modular"],
            present,
        ),
    )
