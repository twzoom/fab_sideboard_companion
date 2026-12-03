"""Apply a previewed rule suggestion to a stored deck (spec "Rule suggestions").

``apply_suggestion`` takes the ``engine.suggestion_plan.Preview`` the user saw,
rebuilds it from the stored deck and writes only when both are equal: the new
tags, the general rule (last), the rewritten and deleted hero rules of the
accepted matchups and the switched-off rules of the kept ones. It never deletes
a matchup and never commits (same conventions as ``store/repo.py``).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.engine.deck_resolution import sync_tags
from fab_sideboard_companion.engine.suggestion_plan import (
    deck_suggestions,
    matchup_with,
    plan_suggestion,
    preview,
)
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import load_inputs

if TYPE_CHECKING:
    import datetime as dt

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs
    from fab_sideboard_companion.engine.suggestion_plan import Preview
    from fab_sideboard_companion.store.models import Deck


class StaleSuggestionError(ValueError):
    """The deck changed since the preview: nothing was written."""


@dataclass(frozen=True)
class Decision:
    """The preview the user saw and the listed matchups to keep as they are."""

    shown: Preview
    keep: frozenset[CardKey] = frozenset()


def apply_suggestion(
    session: Session,
    deck_id: int,
    cards: CardDatabase,
    decision: Decision,
    *,
    today: dt.date,
) -> None:
    """Apply the previewed suggestion; flush.

    Every listed matchup outside ``decision.keep`` accepts. Pattern heroes the
    rule can't reach are kept too.

    Raises:
        StaleSuggestionError: the suggestion is gone or its preview differs from
            the one shown; nothing is written.
        ValueError: ``decision.keep`` names a matchup the preview does not list.
        DeckNotFoundError: no deck has ``deck_id``.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        UnknownCardError: a decklist card is missing from ``cards``.

    """
    shown = decision.shown
    unknown = decision.keep - {entry.hero for entry in shown.entries}
    if unknown:
        msg = f"Not in the preview: {sorted(str(k) for k in unknown)}"
        raise ValueError(msg)
    inputs = load_inputs(session, deck_id, cards)
    _check_current(inputs, cards, shown, today)
    _write(
        session,
        repo.get_deck(session, deck_id),
        inputs,
        cards,
        Decision(shown, decision.keep | set(shown.blocked)),
    )


def _check_current(
    inputs: DeckInputs, cards: CardDatabase, shown: Preview, today: dt.date
) -> None:
    wanted = shown.plan
    if wanted.suggestion in deck_suggestions(inputs, cards):
        plan = plan_suggestion(
            inputs,
            wanted.suggestion,
            cards,
            rule_id=wanted.rule.id,
            tag_name=wanted.tag_name,
        )
        if preview(inputs, plan, cards, today=today) == shown:
            return
    msg = "The deck changed since this preview; look at it again."
    raise StaleSuggestionError(msg)


def _write(
    session: Session,
    deck: Deck,
    inputs: DeckInputs,
    cards: CardDatabase,
    decision: Decision,
) -> None:
    plan = decision.shown.plan
    if plan.tags != inputs.tags:
        plans.save_tags(session, deck, sync_tags(plan.tags, inputs.decklist, cards))
    plans.add_rule_last(session, deck, plan.rule)
    rewrites = {r.hero: r for r in plan.rewrites}
    deleted: list[str] = []
    for matchup in inputs.matchups:
        if matchup.archived:
            continue
        if matchup.hero in decision.keep:
            _, kept = matchup_with(inputs, plan, matchup, cards, keep=True)
            plans.save_matchup(session, deck, kept)
        elif matchup.hero in rewrites:
            for rule in rewrites[matchup.hero].changed:
                plans.save_rule(session, deck, rule)
            deleted.extend(rewrites[matchup.hero].deleted)
    for rule_id in deleted:
        plans.delete_rule(session, deck, rule_id)
