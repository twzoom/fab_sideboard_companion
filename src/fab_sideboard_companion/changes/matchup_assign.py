"""Pick the hero of an imported matchup that has none yet.

A Fabrary matchup whose name maps to no single plan is imported against its
name target (``domain.targets.name_target``). ``assign_matchup`` moves it to
one or more heroes (or class, talent or tag targets) and a plan: the first
gets the matchup itself, with its rule ids, the others copies with new ones.
Note, turn order, swaps, acknowledgments, the Fabrary name and the import
warnings stay, so a later import still skips the name.

A hero's rules are shared by its plans, so nothing leaks: the target's own
rules are switched off in the moved plan, and the moved rules in the target's
other plans (as the import does).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import HeroScope, new_rule_id
from fab_sideboard_companion.domain.targets import TargetKind, parse_target
from fab_sideboard_companion.store import new_cards, pending, plans

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import Matchup
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.store.models import Deck


class AssignError(ValueError):
    """The hero pick is refused; nothing was written."""


@dataclass(frozen=True, slots=True)
class HeroAnswer:
    """The heroes (or targets) and the plan a matchup without a hero goes to."""

    heroes: tuple[CardKey, ...]
    kind: PlanKind = PlanKind.PLAIN
    name: str = ""


def _keys(
    session: Session,
    database: CardDatabase,
    deck: Deck,
    answer: HeroAnswer,
) -> tuple[PlanKey, ...]:
    """Return the plans ``answer`` names, checked against the deck."""
    if not answer.heroes:
        msg = "Pick at least one hero"
        raise AssignError(msg)
    if len(set(answer.heroes)) < len(answer.heroes):
        msg = "A hero is picked twice"
        raise AssignError(msg)
    legal = {card.key for card in database.heroes(deck.format)}
    taken = {matchup.key.slot for matchup in plans.list_matchups(session, deck)}
    keys = []
    for hero in answer.heroes:
        target = parse_target(hero.name)
        if target is None and hero not in legal:
            msg = f"{hero.name} is not a hero legal in this deck's format"
            raise AssignError(msg)
        if target is not None and target.kind is TargetKind.NAME:
            msg = "A matchup can't go to another matchup name"
            raise AssignError(msg)
        try:
            key = PlanKey(hero, answer.kind, answer.name.strip())
        except ValueError as error:
            raise AssignError(str(error)) from error
        if key.slot in taken:
            msg = f"The deck already has a matchup {str(key)!r}"
            raise AssignError(msg)
        keys.append(key)
    return tuple(keys)


def _moved(matchup: Matchup, key: PlanKey, disabled: frozenset[str]) -> Matchup:
    return matchup.replace(
        hero=key.hero,
        kind=key.kind,
        variant_name=key.name,
        turn_order=None if key.built_in else matchup.turn_order,
        disabled_rule_ids=disabled,
    )


def _ids(rules: Sequence[Rule]) -> frozenset[str]:
    return frozenset(rule.id for rule in rules)


def _move(
    session: Session, deck: Deck, old: Matchup, own: Sequence[Rule], key: PlanKey
) -> None:
    """Move ``old`` and its rules ``own`` to ``key``; its old row goes last."""
    others = [m for m in plans.list_matchups(session, deck) if m.hero == key.hero]
    existing = _ids(plans.list_hero_rules(session, deck, key.hero))
    plans.create_matchup(
        session, deck, _moved(old, key, old.disabled_rule_ids | existing)
    )
    for rule in own:
        plans.save_rule(session, deck, rule.replace(scope=HeroScope(hero=key.hero)))
    for matchup in others:
        disabled = matchup.disabled_rule_ids | _ids(own)
        plans.save_matchup(session, deck, matchup.replace(disabled_rule_ids=disabled))
    pending.rename_choices(session, deck, old.key, key)
    new_cards.rename_dismissals(session, deck, old.key, key)
    plans.delete_matchup(session, deck, old.key)


def _copy(
    session: Session, deck: Deck, old: Matchup, own: Sequence[Rule], key: PlanKey
) -> None:
    """Create a copy of ``old`` at ``key``, its rules ``own`` with new ids.

    Like ``_move`` it keeps the switched-off rules that are not its own.
    """
    existing = _ids(plans.list_hero_rules(session, deck, key.hero))
    others = old.disabled_rule_ids - _ids(own)
    plans.create_matchup(session, deck, _moved(old, key, others | existing))
    off = set()
    for rule in own:
        copy = rule.replace(id=new_rule_id(), scope=HeroScope(hero=key.hero))
        saved = plans.add_hero_rule(session, deck, copy, key)
        if rule.id in old.disabled_rule_ids:
            off.add(saved.id)
    if off:
        copied = plans.get_matchup(session, deck, key)
        if copied is not None:
            disabled = copied.disabled_rule_ids | off
            plans.save_matchup(
                session, deck, copied.replace(disabled_rule_ids=disabled)
            )


def assign_matchup(
    session: Session,
    database: CardDatabase,
    deck: Deck,
    plan: PlanKey,
    answer: HeroAnswer,
) -> tuple[PlanKey, ...]:
    """Move the matchup ``plan`` (one without a hero) to ``answer``; flush, never commit.

    Returns:
        The new plans, the moved one first.

    Raises:
        AssignError: ``plan`` is not a matchup without a hero or has other
            plans (rules are shared by hero: moving one plan's would take
            theirs), or ``answer``
            names no hero, one twice, one not legal in the deck's format,
            another matchup name, a bad variant name or a plan the deck has.
            Nothing is written then.

    """
    target = parse_target(plan.hero.name)
    if target is None or target.kind is not TargetKind.NAME:
        msg = f"{plan} is not a matchup without a hero"
        raise AssignError(msg)
    old = plans.get_matchup(session, deck, plan)
    if old is None:
        msg = f"The deck has no matchup {str(plan)!r}"
        raise AssignError(msg)
    if any(
        m.hero == plan.hero and m.key != plan
        for m in plans.list_matchups(session, deck)
    ):
        msg = f"{plan.hero.name} has other plans: delete them first"
        raise AssignError(msg)
    keys = _keys(session, database, deck, answer)
    own = plans.list_hero_rules(session, deck, plan.hero)
    _move(session, deck, old, own, keys[0])
    for key in keys[1:]:
        _copy(session, deck, old, own, key)
    return keys
