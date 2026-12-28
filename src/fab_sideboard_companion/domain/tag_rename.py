"""Rewrite a rule when an opponent tag or a combined tag is renamed.

Pure functions on ``Rule`` values; ``DeckTags.rename_opponent_tag`` and
``rename_combined`` do the tags, ``store/plans.py`` applies both in one transaction. An untouched rule is
returned as the same object.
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


def names_card_tag(rule: Rule, tag: str) -> bool:
    """Return whether a line of ``rule`` targets the cards tagged ``tag``."""
    return any(
        isinstance(line.target, TagTarget) and line.target.tag == tag
        for line in rule.lines
    )


def rename_card_tag_in_rule(rule: Rule, old: str, new: str) -> Rule:
    """Return ``rule`` with ``new`` for ``old`` in its tag lines.

    ``new`` must not be in a line already (``names_card_tag``): a tag is only
    once on a side.
    """
    if not names_card_tag(rule, old):
        return rule
    lines = tuple(
        Line.tag(line.side, new, line.count, concentrate=line.target.concentrate)
        if isinstance(line.target, TagTarget) and line.target.tag == old
        else line
        for line in rule.lines
    )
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
