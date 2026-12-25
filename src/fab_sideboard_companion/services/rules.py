"""Services: general rules."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import Rule, new_rule_id
from fab_sideboard_companion.services.core import _cards, _session, _write_session
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store import plans, repo

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlmodel import Session

    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.store.models import Deck


# --- General rules ------------------------------------------------------------


def _deck_rule(session: Session, deck: Deck, rule_id: str) -> Rule:
    for rule in plans.list_rules(session, deck):
        if rule.id == rule_id:
            return rule
    msg = f"The deck has no rule {rule_id!r}"
    raise plans.RuleNotFoundError(msg)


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


def get_rule(deck_id: int, rule_id: str) -> Rule:
    """Return a rule of the deck.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _session() as session:
        return _deck_rule(session, repo.get_deck(session, deck_id), rule_id)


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
    with _write_session() as session:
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


def change_general_rule(
    deck_id: int,
    rule_id: str,
    change: Callable[[Rule], rule_views.RuleDraft | tuple[str, ...]],
) -> tuple[str, ...]:
    """Save what ``change`` makes of a general rule, read and written in one go.

    ``change`` returns the new draft, or the messages that stop the edit. Returns
    those, or the ones of the draft (empty on success); nothing is written then.

    Raises:
        RuleNotFoundError: the deck has no general rule with that id.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        old = _deck_rule(session, deck, rule_id)
        if old.hero is not None:
            msg = f"The deck has no shared rule {rule_id!r}"
            raise plans.RuleNotFoundError(msg)
        draft = change(old)
        if isinstance(draft, tuple):
            return draft
        built = rule_views.build_rule(
            draft, rule_id=old.id, priority=old.priority, cards=_cards(), hero=None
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
    with _write_session() as session:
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


def delete_rule(deck_id: int, rule_id: str) -> None:
    """Delete the rule (and its disabled-set and pair rows).

    Raises:
        RuleNotFoundError: the deck has no such rule.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        plans.delete_rule(session, repo.get_deck(session, deck_id), rule_id)
        session.commit()
