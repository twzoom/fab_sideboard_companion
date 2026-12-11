"""Services: general rules."""

from typing import TYPE_CHECKING, NamedTuple

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.rules import Rule, new_rule_id
from fab_sideboard_companion.domain.targets import parse_target, targeted_tags
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    current_tags,
)
from fab_sideboard_companion.ui.services.core import _cards, _session

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck


# --- General rules ------------------------------------------------------------


class DeleteImpact(NamedTuple):
    """What deleting a rule takes along."""

    matchups: tuple[str, ...]
    """Heroes of the matchups where the rule is switched off."""
    pairs: int
    """Acknowledged stacking pairs that name the rule."""
    on_in: tuple[PlanKey, ...] | None = None
    """A hero rule of a hero with variants: the plans that have it on."""
    opponent: str = "the hero"
    """What the delete dialog calls the rule's opponent."""


def _deck_rule(session: Session, deck: Deck, rule_id: str) -> Rule:
    for rule in plans.list_rules(session, deck):
        if rule.id == rule_id:
            return rule
    msg = f"The deck has no rule {rule_id!r}"
    raise plans.RuleNotFoundError(msg)


def rules_tab(deck_id: int) -> list[rule_views.RuleRowView]:
    """Return the deck's general rules as list rows (in rule order).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        tags = plans.load_tags(session, deck)
        rules = plans.list_rules(session, deck)
        matchup_heroes = {m.hero for m in plans.list_matchups(session, deck)}
        heroes = cards.heroes(deck.format)
    return rule_views.rule_rows(rules, tags, heroes, matchup_heroes)


def matched_heroes(deck_id: int, draft: rule_views.RuleDraft) -> tuple[str, ...]:
    """Return the legal heroes the draft's condition matches (for its caption).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        tags = plans.load_tags(session, deck)
        heroes = cards.heroes(deck.format)
    return rule_views.matched_heroes(draft, tags, heroes)


def matched_targets(deck_id: int, draft: rule_views.RuleDraft) -> str:
    """Return the " · N class/tag matchup(s)" the draft's condition names, or "".

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        opponents = {m.hero for m in plans.list_matchups(session, deck)}
    return rule_views.target_count_text(
        draft.opponent_tags, draft.classes_talents, opponents, draft.heroes
    )


def get_rule(deck_id: int, rule_id: str) -> Rule:
    """Return a rule of the deck.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        return _deck_rule(session, repo.get_deck(session, deck_id), rule_id)


def editor_options(deck_id: int, rule_id: str | None) -> rule_views.EditorOptions:
    """Return the editor's choice lists from the deck's saved version.

    ``rule_id`` is the rule being edited (its cards and tags stay selectable).

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError, DeckListError, UnknownCardError: as ``tags_view``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        decklist = repo.load_latest(session, deck, cards).decklist
        tags = current_tags(session, deck, decklist, cards)
        rule = None if rule_id is None else _deck_rule(session, deck, rule_id)
        targeted = targeted_tags(
            m.hero.name for m in plans.list_matchups(session, deck)
        )
    return rule_views.editor_options(decklist, cards, tags, rule, targeted)


def save_rule(
    deck_id: int,
    draft: rule_views.RuleDraft,
    rule_id: str | None,
    *,
    plan: PlanKey | None = None,
) -> tuple[str, ...]:
    """Save the draft as a new rule (last) or as an edit of ``rule_id``.

    Without ``plan`` it is a general rule, with one a rule of its hero. A new
    rule gets a fresh id, goes after every other rule of its scope and, as a
    hero rule, is on in ``plan`` only; an edit
    keeps the id, scope and priority and must be in the same scope. Returns the
    messages that stopped it (empty on success); nothing is written then.

    Raises:
        RuleNotFoundError: ``rule_id`` is not a rule of the deck.
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: a new rule and the deck has no matchup ``plan``.

    """
    key = None if plan is None else plan.hero
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        if rule_id is None:
            built = rule_views.build_rule(
                draft, rule_id=new_rule_id(), priority=0, cards=_cards(), hero=key
            )
            if isinstance(built, tuple):
                return built
            if plan is None:
                plans.add_rule_last(session, deck, built)
            else:
                plans.add_hero_rule(session, deck, built, plan)
        else:
            old = _deck_rule(session, deck, rule_id)
            if old.hero != key:
                if old.hero is not None and key is None:
                    return ("Hero-specific rules are edited on the matchup page.",)
                return ("This rule belongs to another scope.",)
            built = rule_views.build_rule(
                draft, rule_id=old.id, priority=old.priority, cards=_cards(), hero=key
            )
            if isinstance(built, tuple):
                return built
            plans.save_rule(session, deck, built)
        session.commit()
    return ()


def move_rule(
    deck_id: int, rule_id: str, step: int, *, hero: str | None = None
) -> None:
    """Move rule ``rule_id`` by ``step`` places (-1 up, 1 down) in its scope.

    The scope is the general rules, or the rules of ``hero``. Every rule of the
    scope gets a new priority (0, 1, 2, ...); a move past either end changes
    nothing.

    Raises:
        RuleNotFoundError: ``rule_id`` is not a rule of that scope in the deck.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    key = None if hero is None else CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        ids = [r.id for r in plans.list_rules(session, deck) if r.hero == key]
        if rule_id not in ids:
            scope = "general" if hero is None else f"{CardKey(hero)}"
            msg = f"The deck has no {scope} rule {rule_id!r}"
            raise plans.RuleNotFoundError(msg)
        index = ids.index(rule_id)
        target = index + step
        if not 0 <= target < len(ids):
            return
        ids[index], ids[target] = ids[target], ids[index]
        plans.reorder_rules(session, deck, ids)
        session.commit()


def rule_delete_impact(deck_id: int, rule_id: str) -> DeleteImpact:
    """Return what deleting ``rule_id`` removes besides the rule itself.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        rule = _deck_rule(session, deck, rule_id)
        matchups = plans.list_matchups(session, deck)
        off = [m.hero.name for m in matchups if rule_id in m.disabled_rule_ids]
        pairs = [
            p
            for p in plans.load_pair_acks(session, deck)
            if rule_id in {p.first, p.second}
        ]
    siblings = [m for m in matchups if m.hero == rule.hero]
    on_in = None
    if len(siblings) > 1 or any(m.kind is not PlanKind.PLAIN for m in siblings):
        on_in = tuple(m.key for m in siblings if m.is_enabled(rule))
    target = None if rule.hero is None else parse_target(rule.hero.name)
    opponent = "the hero" if target is None else "this target"
    return DeleteImpact(tuple(off), len(pairs), on_in, opponent)


def delete_rule(deck_id: int, rule_id: str) -> None:
    """Delete the rule (and its disabled-set and pair rows).

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        plans.delete_rule(session, repo.get_deck(session, deck_id), rule_id)
        session.commit()
