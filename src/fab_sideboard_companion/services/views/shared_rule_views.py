"""Pure view builders of the shared rules page; no Streamlit.

A *shared rule* is a general rule of the deck, shown with the matchups it reaches
and the parts the page lets the user change: who it applies to and each line's
count.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import shared_swap_line
from fab_sideboard_companion.engine.matching import applies, rule_label
from fab_sideboard_companion.services.views import rule_views

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.rules import Rule, Side
    from fab_sideboard_companion.domain.tags import DeckTags


@dataclass(frozen=True)
class ReachView:
    """A live matchup a rule applies to; ``on`` is false where it is switched off."""

    plan: PlanKey
    label: str
    on: bool


@dataclass(frozen=True)
class LineView:
    """One line of a rule; ``editable`` lines can change their count."""

    index: int
    text: str
    side: Side
    count: int
    editable: bool


@dataclass(frozen=True)
class SharedRuleView:
    """One general rule of the page, in rule order."""

    rule_id: str
    title: str
    condition: str
    lines: tuple[LineView, ...]
    heroes: tuple[str, ...]
    """Listed opponents (hero names, target keys)."""
    opponent_tags: tuple[str, ...]
    classes_talents: tuple[str, ...]
    reach: tuple[ReachView, ...]
    is_swap: bool
    """A shared swap (``domain.rules.shared_swap_line``): groups or classes would
    turn it into a plain rule that suggestions and the grid no longer read."""


def editable_lines(rule: Rule) -> frozenset[int]:
    """Return the positions of the lines whose count can change on the page.

    The lines of an equipment swap (the added one and the one it replaces) can't.
    """
    swapped = {line.replaces for line in rule.lines if line.replaces is not None}
    return frozenset(
        index
        for index, line in enumerate(rule.lines)
        if line.replaces is None and line.key not in swapped
    )


def _line_views(rule: Rule, role_names: Iterable[str]) -> tuple[LineView, ...]:
    editable = editable_lines(rule)
    found = []
    for index, line in enumerate(rule.lines):
        single = rule.replace(lines=(line,), name=None)
        found.append(
            LineView(
                index=index,
                text=rule_label(single, tuple(role_names)),
                side=line.side,
                count=line.count,
                editable=index in editable,
            )
        )
    return tuple(found)


def _reach(
    rule: Rule,
    matchups: Iterable[Matchup],
    tags: DeckTags,
    cards: CardDatabase,
    namer: HeroNamer,
) -> tuple[ReachView, ...]:
    found = []
    for matchup in sorted(matchups, key=lambda m: m.key):
        if matchup.archived:
            continue
        hero = matchup.hero
        card = cards.get(hero) if hero in cards else None
        if applies(rule, hero, tags.opponent_tags(hero), card):
            label = matchup.key.display(namer.label(hero.name))
            found.append(ReachView(matchup.key, label, matchup.is_enabled(rule)))
    return tuple(found)


def shared_rule_views(
    rules: Iterable[Rule],
    matchups: Iterable[Matchup],
    tags: DeckTags,
    cards: CardDatabase,
    namer: HeroNamer,
) -> tuple[SharedRuleView, ...]:
    """Return the general rules in rule order, each with the matchups it reaches."""
    matchup_list = list(matchups)
    roles = tags.role_tag_names
    found = []
    for rule in sorted((r for r in rules if r.hero is None), key=_order):
        condition = rule.condition
        found.append(
            SharedRuleView(
                rule_id=rule.id,
                title=rule_label(rule, roles),
                condition=""
                if condition is None
                else rule_views.condition_text(condition),
                lines=_line_views(rule, roles),
                heroes=()
                if condition is None
                else tuple(sorted(k.name for k in condition.heroes)),
                opponent_tags=()
                if condition is None
                else tuple(sorted(condition.opponent_tags)),
                classes_talents=()
                if condition is None
                else tuple(sorted(condition.classes_talents)),
                reach=_reach(rule, matchup_list, tags, cards, namer),
                is_swap=shared_swap_line(rule) is not None,
            )
        )
    return tuple(found)


def _order(rule: Rule) -> tuple[int, str]:
    return rule.priority, rule.id


def hero_options(matchups: Iterable[Matchup], namer: HeroNamer) -> Mapping[str, str]:
    """Return the listable opponents: name (or target key) to label."""
    options: dict[str, str] = {}
    for matchup in matchups:
        if matchup.archived:
            continue
        key: CardKey = matchup.hero
        options[key.name] = (
            rule_views.opponent_name(key)
            if key.name.startswith("@")
            else namer.label(key.name)
        )
    return dict(sorted(options.items(), key=lambda item: item[1].casefold()))
