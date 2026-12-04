"""Rewrite a rule when a role tag or an opponent tag is renamed.

Pure functions on ``Rule`` values; ``DeckTags.rename_role_tag`` and
``rename_opponent_tag`` do the tags and rankings, ``store/plans.py`` applies
both in one transaction. An untouched rule is returned as the same object.
"""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import (
    Action,
    Condition,
    HeroScope,
    Rule,
    TagSwap,
)
from fab_sideboard_companion.domain.targets import Target, TargetKind, parse_target


def _rename_in_action(action: Action, old: str, new: str) -> Action:
    if not isinstance(action, TagSwap) or old not in {action.cut_tag, action.add_tag}:
        return action
    return TagSwap(
        cut_tag=new if action.cut_tag == old else action.cut_tag,
        add_tag=new if action.add_tag == old else action.add_tag,
        count=action.count,
        concentrate=action.concentrate,
    )


def rename_role_tag_in_rule(rule: Rule, old: str, new: str) -> Rule:
    """Return ``rule`` with ``old`` replaced by ``new`` in its tag swaps."""
    actions = tuple(_rename_in_action(a, old, new) for a in rule.actions)
    if all(a is b for a, b in zip(actions, rule.actions, strict=True)):
        return rule
    return rule.replace(actions=actions)


def rename_opponent_tag_in_rule(rule: Rule, old: str, new: str) -> Rule:
    """Return ``rule`` with ``old`` replaced by ``new`` in its condition.

    A set union: when ``new`` is already listed the entries merge. A rule of
    the matchup targeting ``old`` moves to the target ``new``.
    """
    scoped = None if rule.hero is None else parse_target(rule.hero.name)
    if scoped == Target(TargetKind.TAG, old):
        moved = CardKey(Target(TargetKind.TAG, new).name)
        return rule.replace(scope=HeroScope(hero=moved))
    condition = rule.condition
    if condition is None or old not in condition.opponent_tags:
        return rule
    renamed = Condition(
        opponent_tags=(condition.opponent_tags - {old}) | {new},
        classes_talents=condition.classes_talents,
    )
    return rule.replace(condition=renamed)
