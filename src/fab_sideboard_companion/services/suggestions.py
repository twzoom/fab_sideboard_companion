"""Services: rule suggestions."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes import suggestion_apply
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.rules import new_rule_id
from fab_sideboard_companion.engine import suggestion_plan
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import _cards, _session
from fab_sideboard_companion.services.pdf_export import _hero_namer
from fab_sideboard_companion.services.views import suggestion_views
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store.resolution import load_inputs

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.engine.suggestion_plan import Preview
    from fab_sideboard_companion.engine.suggestions import MissingTag, Suggestion


def suggestions(deck_id: int) -> tuple[suggestion_views.SuggestionRow, ...]:
    """Return the deck's rule suggestions (``()`` for an unreadable decklist).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            inputs = load_inputs(session, deck_id, cards)
            found = suggestion_plan.deck_suggestions(inputs, cards)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return ()
        namer = _hero_namer(session, deck.format, cards)
    return suggestion_views.suggestion_rows(found, namer, inputs.tags.role_tag_names)


def suggestion_heading(deck_id: int, suggestion: MissingTag) -> str | None:
    """Return the heading shown before the tag has a name (``None``: gone).

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        repo.get_deck(session, deck_id)
        try:
            inputs = load_inputs(session, deck_id, cards)
            found = suggestion_plan.deck_suggestions(inputs, cards)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
    if suggestion not in found:
        return None
    # The heading names no tag, so any name that is not built in will do.
    plan = suggestion_plan.plan_suggestion(
        inputs, suggestion, cards, rule_id=new_rule_id(), tag_name="unnamed"
    )
    return suggestion_views.plan_title(plan, inputs.tags.role_tag_names)


def preview_suggestion(
    deck_id: int, suggestion: Suggestion, rule_id: str, tag_name: str | None
) -> suggestion_views.PreviewView | None:
    """Return the preview page, or ``None`` when the suggestion is gone.

    Raises:
        ValueError: a missing-tag name that is blank or built in.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            inputs = load_inputs(session, deck_id, cards)
            found = suggestion_plan.deck_suggestions(inputs, cards)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        if suggestion not in found:
            return None
        namer = _hero_namer(session, deck.format, cards)
        default = deck.turn_order_default
    plan = suggestion_plan.plan_suggestion(
        inputs, suggestion, cards, rule_id=rule_id, tag_name=tag_name
    )
    shown = suggestion_plan.preview(inputs, plan, cards, today=core.today())
    return suggestion_views.preview_view(shown, cards, default, namer)


def apply_suggestion(deck_id: int, shown: Preview, keep: frozenset[PlanKey]) -> None:
    """Apply the previewed suggestion; ``keep`` are the matchups to keep as is.

    Raises:
        StaleSuggestionError: the deck changed since the preview.
        DeckNotFoundError: the deck was deleted.

    """
    cards = _cards()
    with _session() as session:
        suggestion_apply.apply_suggestion(
            session,
            deck_id,
            cards,
            suggestion_apply.Decision(shown, keep),
            today=core.today(),
        )
        session.commit()


def preview_by_key(
    deck_id: int, key: str, rule_id: str, tag_name: str | None
) -> tuple[Preview, suggestion_views.PreviewView] | None:
    """Return the engine preview with its view for the suggestion with ``key``.

    ``None`` when no suggestion has that key any more. The engine preview is what
    ``apply_suggestion`` takes back.

    Raises:
        ValueError: a missing-tag name that is blank or built in.
        LoadoutChoiceNeededError: the default loadout needs a choice.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    found = next(
        (r.suggestion for r in suggestions(deck_id) if r.key == key),
        None,
    )
    if found is None:
        return None
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            inputs = load_inputs(session, deck_id, cards)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        namer = _hero_namer(session, deck.format, cards)
        default = deck.turn_order_default
    plan = suggestion_plan.plan_suggestion(
        inputs, found, cards, rule_id=rule_id, tag_name=tag_name
    )
    shown = suggestion_plan.preview(inputs, plan, cards, today=core.today())
    return shown, suggestion_views.preview_view(shown, cards, default, namer)
