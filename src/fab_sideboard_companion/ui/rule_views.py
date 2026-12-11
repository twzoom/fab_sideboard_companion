"""Pure builders for the Rules tab (no Streamlit): list rows, the editor draft.

``services`` reads the library and calls these. A ``RuleDraft`` holds plain UI
values (a card picked or not, counts, booleans), converts to and from a
``Rule`` (``draft_from_rule``, ``build_rule``) and says what is wrong in
readable lines, never raw pydantic text. Every line has a ``uid`` that never
changes when lines are removed (the screen keys its widgets by it).
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pydantic import ValidationError

from fab_sideboard_companion.domain.cards import SUPERTYPES
from fab_sideboard_companion.domain.loadout import is_loadout_item
from fab_sideboard_companion.domain.rule_pairs import pair_problems
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_NAME_LENGTH,
    CardTarget,
    Condition,
    HeroScope,
    Line,
    Rule,
    Side,
    TagTarget,
    rule_order,
)
from fab_sideboard_companion.domain.tag_stats import is_role_stat, tag_label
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
    from fab_sideboard_companion.domain.tags import DeckTags

NOT_IN_DECKLIST = " (not in the decklist)"


# --- The list --------------------------------------------------------------------


@dataclass(frozen=True)
class RuleRowView:
    """One general rule of the list."""

    rule_id: str
    title: str
    caption: str | None
    """The line summary under a named rule's title; ``None`` when unnamed."""
    condition: str
    matches: str


def display_name(slug: str) -> str:
    """Return a class or talent slug as shown ("wizard" is "Wizard")."""
    return slug.replace("-", " ").title()


def opponent_name(key: CardKey) -> str:
    """Return a listed opponent as shown: a hero's name, a target's label."""
    target = parse_target(key.name)
    return key.name if target is None else target.label


def condition_text(condition: Condition) -> str:
    """Return "vs. aggro or Wizard or Kano": tags, classes and talents, heroes."""
    parts = (
        sorted(condition.opponent_tags)
        + [display_name(slug) for slug in sorted(condition.classes_talents)]
        + sorted(opponent_name(key) for key in condition.heroes)
    )
    return "vs. " + " or ".join(parts)


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def target_count_text(
    opponent_tags: Collection[str],
    classes_talents: Collection[str],
    matchup_heroes: Collection[CardKey],
    heroes: Collection[CardKey] = (),
) -> str:
    """Return " · N class/tag matchup(s)" for the targets a condition names.

    ``matchup_heroes`` are the opponents with a matchup; "" when none of their
    targets is named or listed (``heroes``: the condition's listed opponents).
    """
    count = sum(
        1
        for key in set(matchup_heroes)
        if (target := parse_target(key.name)) is not None
        and (
            key in heroes
            or named_by(
                target,
                opponent_tags=frozenset(opponent_tags),
                classes_talents=frozenset(classes_talents),
            )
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
                rule.condition.heroes,
            )
        roles = tags.role_tag_names
        caption = rule_label(rule.replace(name=None), roles) if rule.name else None
        condition = "" if rule.condition is None else condition_text(rule.condition)
        rows.append(
            RuleRowView(
                rule_id=rule.id,
                title=rule_label(rule, roles),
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
class LineDraft:
    """One line of the editor: add or remove a count of a card or a tag.

    ``key`` is the card of a card line, ``tag`` the tag of a tag line (``None``:
    not picked yet). ``replaces`` is the removed item an added equipment or weapon
    takes the place of.
    """

    uid: int
    side: Side = Side.REMOVE
    tag_line: bool = False
    key: CardKey | None = None
    tag: str | None = None
    count: int = 1
    concentrate: bool = False
    replaces: CardKey | None = None


@dataclass(frozen=True)
class RuleDraft:
    """Everything the editor holds for one rule."""

    name: str = ""
    opponent_tags: tuple[str, ...] = ()
    classes_talents: tuple[str, ...] = ()
    heroes: frozenset[CardKey] = frozenset()
    """Listed opponents: kept through an edit; the editor has no field for them."""
    lines: tuple[LineDraft, ...] = ()
    next_uid: int = 1
    """The next unused uid (lines are keyed by it, never by position)."""


def new_draft() -> RuleDraft:
    """Return an empty draft (a new rule)."""
    return RuleDraft()


def _line_draft(uid: int, line: Line) -> LineDraft:
    target = line.target
    if isinstance(target, TagTarget):
        return LineDraft(
            uid,
            line.side,
            tag_line=True,
            tag=target.tag,
            count=line.count,
            concentrate=target.concentrate,
        )
    return LineDraft(
        uid, line.side, key=target.key, count=line.count, replaces=line.replaces
    )


def draft_from_lines(lines: Iterable[Line], base: RuleDraft | None = None) -> RuleDraft:
    """Return ``base`` (else an empty draft) with ``lines`` as its lines."""
    draft = base or RuleDraft()
    made = tuple(
        _line_draft(draft.next_uid + number, line) for number, line in enumerate(lines)
    )
    return replace(draft, lines=made, next_uid=draft.next_uid + len(made))


def draft_from_rule(rule: Rule) -> RuleDraft:
    """Return the draft of a rule (the editor's start for an edit)."""
    condition = rule.condition
    base = RuleDraft(
        name=rule.name or "",
        opponent_tags=()
        if condition is None
        else tuple(sorted(condition.opponent_tags)),
        classes_talents=()
        if condition is None
        else tuple(sorted(condition.classes_talents)),
        heroes=frozenset() if condition is None else condition.heroes,
    )
    return draft_from_lines(rule.lines, base)


def add_line(draft: RuleDraft, side: Side, *, tag_line: bool = False) -> RuleDraft:
    """Return the draft with an empty line at the end."""
    made = LineDraft(draft.next_uid, side, tag_line=tag_line)
    return replace(draft, lines=(*draft.lines, made), next_uid=draft.next_uid + 1)


def remove_line(draft: RuleDraft, uid: int) -> RuleDraft:
    """Return the draft without line ``uid``; the others keep their uids.

    A line that replaced it loses its ``replaces``.
    """
    gone = next((line for line in draft.lines if line.uid == uid), None)
    if gone is None:
        msg = f"The draft has no line {uid}"
        raise ValueError(msg)
    kept = tuple(
        replace(line, replaces=None)
        if gone.key is not None and line.replaces == gone.key
        else line
        for line in draft.lines
        if line.uid != uid
    )
    return replace(draft, lines=kept)


def replace_line(draft: RuleDraft, line: LineDraft) -> RuleDraft:
    """Return the draft with the line of the same ``uid`` replaced."""
    lines = tuple(line if old.uid == line.uid else old for old in draft.lines)
    return replace(draft, lines=lines)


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


def _problem_line(item: ErrorDetails) -> str:
    """Return one readable line for a pydantic error (never its raw text)."""
    kind = item["type"]
    if kind == "value_error":
        return item["msg"].removeprefix("Value error, ")
    names = [part for part in item["loc"] if isinstance(part, str)]
    field = next((n for n in reversed(names) if n != "kind"), "value")
    if kind in _BOUND_TYPES:
        return f"{field} must be between 1 and {MAX_COUNT}."
    if kind == "too_long":
        return f"{field} has too many entries."
    return f"{field} is not valid."


def _problems(error: ValidationError) -> list[str]:
    return [_problem_line(item) for item in error.errors()]


def _build_line(line: LineDraft) -> tuple[Line | None, list[str]]:
    """Return the domain line, or the problems that stop it."""
    if line.tag_line:
        if not line.tag:
            return None, ["pick a tag."]
        target: CardTarget | TagTarget = TagTarget(
            tag=line.tag, concentrate=line.concentrate and line.side is Side.REMOVE
        )
        return Line(side=line.side, target=target, count=line.count), []
    if line.key is None:
        return None, ["pick a card."]
    made = Line(
        side=line.side,
        target=CardTarget(key=line.key),
        count=line.count,
        replaces=line.replaces if line.side is Side.ADD else None,
    )
    return made, []


def _name_problem(name: str) -> str | None:
    if len(name.strip()) > MAX_NAME_LENGTH:
        return f"The name has at most {MAX_NAME_LENGTH} characters."
    return None


def _built_lines(draft: RuleDraft) -> tuple[list[Line], list[str]]:
    built: list[Line] = []
    messages: list[str] = []
    for number, line in enumerate(draft.lines, start=1):
        head = f"Line {number}: "
        try:
            made, found = _build_line(line)
        except ValidationError as error:
            messages.extend(head + text for text in _problems(error))
            continue
        messages.extend(head + text for text in found)
        if made is not None:
            built.append(made)
    return built, messages


def build_rule(
    draft: RuleDraft,
    *,
    rule_id: str,
    priority: int,
    cards: CardDatabase,
    hero: CardKey | None = None,
) -> Rule | tuple[str, ...]:
    """Return the rule of ``draft``, or readable messages.

    Without ``hero`` it is a general rule (a condition is required); with one it
    is that hero's rule: no condition, the draft's condition fields are ignored.
    A blank name means no name. Equipment and weapon lines must pair up
    (``domain.rule_pairs.pair_problems``); structural messages name a line by its number,
    pairing messages name the cards.
    """
    messages: list[str] = []
    problem = _name_problem(draft.name)
    if problem:
        messages.append(problem)
    if hero is None and not (
        draft.opponent_tags or draft.classes_talents or draft.heroes
    ):
        messages.append("Add an opponent tag or a class or talent.")
    if not draft.lines:
        messages.append("Add at least one line.")
    built, found = _built_lines(draft)
    messages.extend(found)
    if messages:
        return tuple(messages)
    try:
        condition = (
            None
            if hero is not None
            else Condition(
                opponent_tags=frozenset(draft.opponent_tags),
                classes_talents=frozenset(draft.classes_talents),
                heroes=draft.heroes,
            )
        )
        rule = Rule(
            id=rule_id,
            name=draft.name.strip() or None,
            scope=GENERAL if hero is None else HeroScope(hero=hero),
            condition=condition,
            lines=tuple(built),
            priority=priority,
        )
    except ValidationError as error:
        return tuple(_problems(error))
    pairing = pair_problems(rule, cards)
    return tuple(pairing) if pairing else rule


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
            heroes=draft.heroes,
        )
    except ValidationError:
        return ()
    return tuple(
        sorted(
            hero.key.name
            for hero in heroes
            if hero.key in condition.heroes
            or condition.matches(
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
    """Every choice list of the editor, from the current decklist."""

    remove_cards: tuple[CardOption, ...]
    """Main-deck cards and worn equipment (removed lines)."""
    add_cards: tuple[CardOption, ...]
    """Sideboard cards and spare equipment (added lines)."""
    loadout: frozenset[CardKey]
    """The equipment and weapons among the cards: they need a swap partner."""
    tags: tuple[str, ...]
    """Tags a deck card has, plus those the stored rule names."""
    remove_tags: tuple[str, ...]
    """``tags`` without ``core``."""
    opponent_tags: tuple[str, ...]
    classes_talents: tuple[str, ...]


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


def _named(rule: Rule | None, side: Side) -> list[CardKey]:
    """Return the cards a stored rule names on ``side``."""
    lines = () if rule is None else rule.lines
    return [k for line in lines if line.side is side and (k := line.key) is not None]


def _rule_tags(rule: Rule | None, side: Side) -> list[str]:
    lines = () if rule is None else rule.lines
    return [
        line.target.tag
        for line in lines
        if line.side is side and isinstance(line.target, TagTarget)
    ]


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
    present = decklist.card_keys
    worn = set(decklist.default_loadout)
    spare = worn | set(decklist.side_equipment)
    loadout = frozenset(
        key for key in spare if is_loadout_item(cards.get(key))
    ) | frozenset(
        key
        for key in (*_named(rule, Side.REMOVE), *_named(rule, Side.ADD))
        if key in cards and is_loadout_item(cards.get(key))
    )
    ranked = [option.tag for option in tag_views.ranking_options(tags)]
    extra = sorted(
        {*_rule_tags(rule, Side.REMOVE), *_rule_tags(rule, Side.ADD)} - set(ranked)
    )
    all_tags = [*ranked, *extra]
    opponent_names = set(tags.opponent_tag_names) | set(TURN_ORDER_TAGS) | targeted
    if rule is not None and rule.condition is not None:
        opponent_names |= rule.condition.opponent_tags
    return EditorOptions(
        remove_cards=_options(
            set(decklist.main) | worn, _named(rule, Side.REMOVE), present
        ),
        add_cards=_options(
            set(decklist.side_cards) | spare, _named(rule, Side.ADD), present
        ),
        loadout=loadout,
        tags=tuple(all_tags),
        remove_tags=tuple(t for t in all_tags if t.casefold() != CORE),
        opponent_tags=tuple(sorted(opponent_names, key=lambda n: (n.casefold(), n))),
        classes_talents=tuple(sorted(SUPERTYPES)),
    )


def tag_names(tags: Sequence[str]) -> dict[str, str]:
    """Return each tag with how a picker shows it (``tag_label``).

    The role tags among ``tags`` decide when an inferred label adds its tag.
    """
    roles = {tag for tag in tags if is_role_stat(tag)}
    return {tag: tag_label(tag, roles) for tag in tags}
