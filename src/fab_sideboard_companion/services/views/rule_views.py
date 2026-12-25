"""Pure builders for the Rules tab: list rows, the editor draft.

``services`` reads the library and calls these. A ``RuleDraft`` holds plain UI
values (a card picked or not, counts, booleans), converts to and from a
``Rule`` (``draft_from_rule``, ``build_rule``) and says what is wrong in
readable lines, never raw pydantic text. Every line has a ``uid`` that never
changes when lines are removed (a UI can key its widgets by it).
"""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pydantic import ValidationError

from fab_sideboard_companion.domain.rule_pairs import pair_problems
from fab_sideboard_companion.domain.rules import (
    GENERAL,
    MAX_COUNT,
    MAX_NAME_LENGTH,
    CardTarget,
    Condition,
    Line,
    Rule,
    Side,
    TagTarget,
)
from fab_sideboard_companion.domain.targets import parse_target

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pydantic_core import ErrorDetails

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.tags import DeckTags

# --- The list --------------------------------------------------------------------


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
) -> Rule | tuple[str, ...]:
    """Return the general rule of ``draft``, or readable messages.

    A condition is required and a blank name means no name. Equipment and weapon
    lines must pair up (``domain.rule_pairs.pair_problems``); structural messages
    name a line by its number, pairing messages name the cards.
    """
    messages: list[str] = []
    problem = _name_problem(draft.name)
    if problem:
        messages.append(problem)
    if not (draft.opponent_tags or draft.classes_talents or draft.heroes):
        messages.append("Add an opponent tag or a class or talent.")
    if not draft.lines:
        messages.append("Add at least one line.")
    built, found = _built_lines(draft)
    messages.extend(found)
    if messages:
        return tuple(messages)
    try:
        condition = Condition(
            opponent_tags=frozenset(draft.opponent_tags),
            classes_talents=frozenset(draft.classes_talents),
            heroes=draft.heroes,
        )
        rule = Rule(
            id=rule_id,
            name=draft.name.strip() or None,
            scope=GENERAL,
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
