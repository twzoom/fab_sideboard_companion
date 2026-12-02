"""Copy one deck's sideboard plan into a new deck (a fork, #35).

Copies the deck's tags (role, core, rankings, opponent), statistic tags, rules
with their order, matchups and stacking pair acknowledgments, and the turn-order
default. Rule ids are global, so every copied rule gets a new id; the matchups'
switched-off rules and the pair acks follow the new ids. Not copied: the
decklist, names, link, loadout choice, import warnings, a matchup's
``fabrary_name``, acknowledged fingerprints (a fingerprint can hold a rule id and
cannot be rewritten), matchup notices, the change log and a pending review.
``archived`` is copied only between decks of one format.

Same conventions as ``store/plans.py``: flushes, never commits.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlmodel import select

from fab_sideboard_companion.domain.rules import RulePair, new_rule_id
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.models import (
    MatchupRow,
    PairAckRow,
    RuleRow,
    StatTagRow,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.domain.enums import TurnOrder
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True)
class PlanCopy:
    """What ``copy_plan`` copied (tags count (card, tag) pairs), and the turn-order default."""

    role_tags: int
    opponent_tags: int
    rules: int
    matchups: int
    turn_order: TurnOrder

    @property
    def total(self) -> int:
        """Return the number of copied items."""
        return self.role_tags + self.opponent_tags + self.rules + self.matchups


def _is_empty(session: Session, deck: Deck) -> bool:
    tags = plans.load_tags(session, deck)
    deck_id = deck.id
    if tags.role or tags.core or tags.opponent or tags.rankings:
        return False
    return not any(
        session.exec(select(table).where(table.deck_id == deck_id)).first()
        for table in (StatTagRow, RuleRow, MatchupRow, PairAckRow)
    )


def count_plan(session: Session, deck: Deck) -> PlanCopy:
    """Return what ``copy_plan`` would copy from ``deck``."""
    tags = plans.load_tags(session, deck)
    return PlanCopy(
        role_tags=len(tags.role),
        opponent_tags=len(tags.opponent),
        rules=len(plans.list_rules(session, deck)),
        matchups=len(plans.list_matchups(session, deck)),
        turn_order=deck.turn_order_default,
    )


def copy_plan(session: Session, source: Deck, target: Deck) -> PlanCopy:
    """Copy ``source``'s plan into ``target``; flush.

    Raises:
        ValueError: both are the same deck, have other heroes, or ``target``
            already holds a tag, rule, matchup or pair ack; a deck is not
            loaded in ``session`` or not saved yet.

    """
    if source.id == target.id:
        msg = "A deck can't copy its own plan"
        raise ValueError(msg)
    if (source.hero_name, source.hero_pitch) != (target.hero_name, target.hero_pitch):
        msg = "A plan copies only between decks of one hero"
        raise ValueError(msg)
    if not _is_empty(session, target):
        msg = "The target deck already has a plan"
        raise ValueError(msg)
    tags = plans.load_tags(session, source)
    plans.save_tags(session, target, tags)
    plans.save_stat_tags(session, target, plans.load_stat_tags(session, source))
    new_ids: dict[str, str] = {}
    rules = plans.list_rules(session, source)
    for rule in rules:  # in order, so ids made later sort later (ties keep order)
        new_ids[rule.id] = new_rule_id()
        plans.save_rule(session, target, rule.replace(id=new_ids[rule.id]))
    matchups = plans.list_matchups(session, source)
    for matchup in matchups:
        plans.create_matchup(
            session,
            target,
            matchup.replace(
                disabled_rule_ids=frozenset(
                    new_ids[rule_id] for rule_id in matchup.disabled_rule_ids
                ),
                acknowledged_fingerprints=frozenset(),
                fabrary_name=None,
                import_warnings=(),
                archived=matchup.archived and source.format == target.format,
            ),
        )
    for pair in plans.load_pair_acks(session, source):
        plans.acknowledge_pair(
            session, target, RulePair.of(new_ids[pair.first], new_ids[pair.second])
        )
    repo.set_turn_order_default(session, target, source.turn_order_default)
    return count_plan(session, source)
