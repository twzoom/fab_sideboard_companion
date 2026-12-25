"""Approve a pending review: write the version and the results.

``apply_review`` writes in the caller's transaction and never commits. Every
check runs before the first write: the review opens (stale and unreadable stages
raise there) and no matchup may end in an Ignore error (``ReviewIncompleteError``;
the spec keeps such a matchup in the review). It then writes, in this order: the
sync (``confirm_sync``: version, deck facts), the synced tags, the core locks the user answered, the
fixed and
dropped rules, the new Ignore rules and the matchups whose disabled set changed,
and deletes the pending review with its choices.
"""

from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import core_lock, new_cards
from fab_sideboard_companion.changes.review import Applied, open_review
from fab_sideboard_companion.changes.sync_confirm import (
    confirm_sync,
    save_modular_zones,
)
from fab_sideboard_companion.changes.sync_stage import SyncError, load_deck
from fab_sideboard_companion.store import pending, plans

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.review import Review
    from fab_sideboard_companion.store.models import Deck


class ReviewIncompleteError(SyncError):
    """A matchup's Ignore ended in an error: it stays in the review."""


def _write_rules(session: Session, deck: Deck, review: Review) -> None:
    kept = {rule.id: rule for rule in review.new.rules}
    for rule_id in dict.fromkeys(a.rule.id for a in review.fixes):  # once a rule
        rule = kept.get(rule_id)
        if rule is None:
            plans.delete_rule(session, deck, rule_id)
        else:
            plans.save_rule(session, deck, rule)
    for result in review.preserved:
        for rule in result.rules:
            plans.add_hero_rule(session, deck, rule, result.plan)


def _write_matchups(session: Session, deck: Deck, review: Review) -> None:
    """Switch off in each matchup what its Ignore switched off.

    Added to the stored sets, which already hold what ``_write_rules`` switched
    off (a frozen rule is on in its own matchup only).
    """
    disabled = {result.plan: result.disabled for result in review.preserved}
    left = {rule.id for rule in plans.list_rules(session, deck)}
    for matchup in plans.list_matchups(session, deck):
        added = disabled.get(matchup.key, frozenset()) & left
        if not added <= matchup.disabled_rule_ids:
            plans.save_matchup(
                session,
                deck,
                matchup.replace(disabled_rule_ids=matchup.disabled_rule_ids | added),
            )


def _write_core(
    session: Session, deck: Deck, database: CardDatabase, review: Review
) -> None:
    """Lock and unlock the cards as the review's core answers say."""
    now = review.new.tags.core
    ends = {s.key: review.core_of(s) for s in review.core}
    lock = sorted(key for key, core in ends.items() if core and key not in now)
    unlock = sorted(key for key, core in ends.items() if not core and key in now)
    if lock or unlock:
        core_lock.write_core(session, deck, database, lock=lock, unlock=unlock)


def apply_review(
    session: Session, database: CardDatabase, deck_id: int, *, today: dt.date
) -> Applied:
    """Approve the deck's pending review; flush, never commit.

    Raises:
        ReviewIncompleteError: a matchup's Ignore ended in an error.
        NoPendingReviewError, PendingUnreadableError, StaleSyncError: see
            ``open_review``.

    """
    review = open_review(session, database, deck_id, today=today)
    stuck = [str(r.plan) for r in review.preserved if r.error is not None]
    if stuck:
        msg = f"Ignore could not keep the result in: {', '.join(stuck)}"
        raise ReviewIncompleteError(msg)
    deck = load_deck(session, deck_id, "deck")
    result = confirm_sync(
        session, database, review.staged, loadout_choice=review.loadout_choice
    )
    save_modular_zones(session, deck_id, review.modular_zones)
    plans.save_tags(session, deck, review.analysis.tags)
    _write_core(session, deck, database, review)
    _write_rules(session, deck, review)
    _write_matchups(session, deck, review)
    new_cards.record(
        session, database, review.staged, review.staged.decklist, today=today
    )
    pending.delete_pending(session, deck)
    return Applied(result)
