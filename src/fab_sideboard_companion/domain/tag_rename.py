"""Rewrite a rule when a role tag or an opponent tag is renamed.

Pure functions on ``Rule`` values; ``DeckTags.rename_role_tag`` and
``rename_opponent_tag`` do the tags and rankings, ``store/plans.py`` applies
both in one transaction. An untouched rule is returned as the same object.
"""

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import (
    Condition,
    HeroScope,
    Line,
    Rule,
    TagTarget,
)
from fab_sideboard_companion.domain.targets import Target, TargetKind, parse_target


def _rename_in_line(line: Line, old: str, new: str) -> Line:
    target = line.target
    if not isinstance(target, TagTarget) or target.tag != old:
        return line
    renamed = TagTarget(tag=new, concentrate=target.concentrate)
    return Line(side=line.side, target=renamed, count=line.count)


def rename_role_tag_in_rule(rule: Rule, old: str, new: str) -> Rule:
    """Return ``rule`` with ``old`` replaced by ``new`` in its tag lines."""
    lines = tuple(_rename_in_line(line, old, new) for line in rule.lines)
    if all(a is b for a, b in zip(lines, rule.lines, strict=True)):
        return rule
    return rule.replace(lines=lines)


def rename_opponent_tag_in_rule(rule: Rule, old: str, new: str) -> Rule:
    """Return ``rule`` with ``old`` replaced by ``new`` in its condition.

    A set union: when ``new`` is already listed the entries merge. A rule of
    the matchup targeting ``old`` moves to the target ``new``, and so does a
    condition's listed ``old`` tag matchup.
    """
    scoped = None if rule.hero is None else parse_target(rule.hero.name)
    if scoped == Target(TargetKind.TAG, old):
        moved = CardKey(Target(TargetKind.TAG, new).name)
        return rule.replace(scope=HeroScope(hero=moved))
    condition = rule.condition
    listed = CardKey(Target(TargetKind.TAG, old).name)
    if condition is None or (
        old not in condition.opponent_tags and listed not in condition.heroes
    ):
        return rule
    tags = condition.opponent_tags
    heroes = condition.heroes
    if old in tags:
        tags = (tags - {old}) | {new}
    if listed in heroes:
        heroes = (heroes - {listed}) | {CardKey(Target(TargetKind.TAG, new).name)}
    renamed = Condition(
        opponent_tags=tags,
        classes_talents=condition.classes_talents,
        heroes=heroes,
    )
    return rule.replace(condition=renamed)
