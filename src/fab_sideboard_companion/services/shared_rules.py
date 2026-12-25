"""Services: the page of the deck's shared (general) rules."""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import SUPERTYPES, CardKey
from fab_sideboard_companion.services import matchups as matchup_service
from fab_sideboard_companion.services import rules as rule_service
from fab_sideboard_companion.services.core import _cards, _session
from fab_sideboard_companion.services.pdf_export import _hero_namer
from fab_sideboard_companion.services.views import rule_views, shared_rule_views
from fab_sideboard_companion.store import plans, repo

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.services.views.shared_rule_views import (
        SharedRuleView,
    )


@dataclass(frozen=True)
class SharedRulesView:
    """What the shared rules page lists."""

    rules: tuple[SharedRuleView, ...]
    hero_options: Mapping[str, str]
    """Opponents a rule can list: name (or target key) to label."""
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    """The opponent tags (groups) with their heroes (names), by tag name."""
    group_hero_options: tuple[str, ...]
    """The heroes a group can be given (names)."""
    class_options: tuple[str, ...]


@dataclass(frozen=True)
class Who:
    """Whom a rule applies to: listed opponents, opponent tags, classes and talents."""

    heroes: frozenset[str] = frozenset()
    opponent_tags: frozenset[str] = frozenset()
    classes_talents: frozenset[str] = frozenset()


def shared_rules_view(deck_id: int) -> SharedRulesView:
    """Return the deck's general rules in order with the matchups they reach.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        rules = plans.list_rules(session, deck)
        matchups = plans.list_matchups(session, deck)
        tags = plans.load_tags(session, deck)
        namer = _hero_namer(session, deck.format, cards)
        heroes = cards.heroes(deck.format)
    groups = tuple(
        (name, tuple(sorted(h.name for h, tag in tags.opponent if tag == name)))
        for name in sorted(tags.opponent_tag_names)
    )
    return SharedRulesView(
        rules=shared_rule_views.shared_rule_views(rules, matchups, tags, cards, namer),
        hero_options=shared_rule_views.hero_options(matchups, namer),
        groups=groups,
        group_hero_options=tuple(sorted(h.key.name for h in heroes)),
        class_options=tuple(sorted(SUPERTYPES)),
    )


def edit_shared_rule(
    deck_id: int, rule_id: str, who: Who, counts: Mapping[int, int]
) -> tuple[str, ...]:
    """Change whom a general rule applies to and its lines' counts.

    ``counts`` maps a line's position to its new count. Returns the messages that
    stopped it (empty on success); nothing is written then.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """

    def change(rule: Rule) -> rule_views.RuleDraft | tuple[str, ...]:
        if not set(counts) <= shared_rule_views.editable_lines(rule):
            return (
                "A count can only change on a line of the rule that is not part of an equipment swap.",
            )
        draft = rule_views.draft_from_rule(rule)
        lines = tuple(
            replace(line, count=counts.get(index, line.count))
            for index, line in enumerate(draft.lines)
        )
        return replace(
            draft,
            heroes=frozenset(CardKey(name) for name in who.heroes),
            opponent_tags=tuple(sorted(who.opponent_tags)),
            classes_talents=tuple(sorted(who.classes_talents)),
            lines=lines,
        )

    return rule_service.change_general_rule(deck_id, rule_id, change)


def reach_of(deck_id: int, who: Who) -> tuple[str, ...]:
    """Return the legal heroes a condition (not saved yet) matches, as names.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    draft = rule_views.RuleDraft(
        opponent_tags=tuple(sorted(who.opponent_tags)),
        classes_talents=tuple(sorted(who.classes_talents)),
        heroes=frozenset(CardKey(name) for name in who.heroes),
    )
    return rule_service.matched_heroes(deck_id, draft)


def _general(deck_id: int, rule_id: str) -> Rule:
    """Return the general rule ``rule_id``; a hero rule is no shared rule.

    Raises:
        RuleNotFoundError: the deck has no general rule with that id.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    rule = rule_service.get_rule(deck_id, rule_id)
    if rule.hero is not None:
        msg = f"The deck has no shared rule {rule_id!r}"
        raise plans.RuleNotFoundError(msg)
    return rule


def delete_shared_rule(deck_id: int, rule_id: str) -> None:
    """Delete a general rule (``RuleNotFoundError`` for any other)."""
    _general(deck_id, rule_id)
    rule_service.delete_rule(deck_id, rule_id)


def set_shared_rule_enabled(
    deck_id: int, plan: PlanKey, rule_id: str, *, enabled: bool
) -> None:
    """Switch a general rule on or off in a matchup.

    Raises:
        RuleNotFoundError: the deck has no general rule with that id.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _general(deck_id, rule_id)
    matchup_service.set_rule_enabled(deck_id, plan, rule_id, enabled=enabled)
