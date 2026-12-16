"""The shared rule routes: the page, its edits, the groups and the suggestions.

Every edit answers with the fresh page (``SharedRulesOut``). A previewed
suggestion waits in the drafts store (``PreviewDraft``) until it is applied.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, Path

from fab_sideboard_companion import services
from fab_sideboard_companion.api.matchup_schemas import RULE_ID, PlanOut
from fab_sideboard_companion.api.routes import (
    DeckId,
    Drafts,
    decks_router,
    require_ready,
)
from fab_sideboard_companion.api.rule_schemas import (
    ApplyIn,
    EditRuleIn,
    EntryOut,
    GroupHeroesIn,
    GroupIn,
    GroupNameIn,
    GroupOut,
    MoveRuleIn,
    NewFlagOut,
    OfferOut,
    OptionOut,
    PreviewIn,
    PreviewOut,
    ReachedOut,
    ReachIn,
    RulePlanIn,
    SharedRuleOut,
    SharedRulesOut,
    SideOut,
    SpanOut,
    SuggestionOut,
    WhoIn,
)
from fab_sideboard_companion.changes.matchup_lifecycle import NotSuggestedError
from fab_sideboard_companion.domain.rules import new_rule_id
from fab_sideboard_companion.engine.suggestions import MissingTag
from fab_sideboard_companion.services.drafts import DraftNotFoundError

if TYPE_CHECKING:
    from fab_sideboard_companion.engine.suggestion_plan import Preview
    from fab_sideboard_companion.services.views import suggestion_views

rules_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_ready)],
    responses=decks_router.responses,
)

type RuleId = Annotated[str, Path(pattern=RULE_ID)]
type GroupName = Annotated[str, Path(min_length=1, max_length=100)]


@dataclass(frozen=True)
class PreviewDraft:
    """A previewed suggestion, kept until the user applies or drops it."""

    deck_id: int
    preview: Preview


def _who(body: WhoIn) -> services.Who:
    return services.Who(
        heroes=frozenset(body.heroes),
        opponent_tags=frozenset(body.opponent_tags),
        classes_talents=frozenset(body.classes_talents),
    )


def _spans(text: tuple[suggestion_views.Span, ...]) -> list[SpanOut]:
    return [SpanOut.model_validate(span) for span in text]


def _suggestion(entry: suggestion_views.SuggestionEntry) -> SuggestionOut:
    first = entry.offers[0].row
    return SuggestionOut(
        text=_spans(entry.text),
        heroes=first.heroes,
        hero_names=sorted(h.name for h in first.suggestion.heroes),
        offers=[
            OfferOut(
                key=offer.row.key,
                dismiss_key=offer.dismiss_key,
                text=_spans(offer.row.text),
                needs_name=isinstance(offer.row.suggestion, MissingTag),
            )
            for offer in entry.offers
        ],
    )


def _page(deck_id: int) -> SharedRulesOut:
    """Return the page: rules, suggestions, groups and the choice lists."""
    view = services.shared_rules_view(deck_id)
    return SharedRulesOut(
        rules=[SharedRuleOut.model_validate(r) for r in view.rules],
        suggestions=[_suggestion(e) for e in services.suggestion_entries(deck_id)],
        hero_options=[OptionOut(name=n, label=v) for n, v in view.hero_options.items()],
        groups=[GroupOut(name=n, heroes=list(h)) for n, h in view.groups],
        group_hero_options=list(view.group_hero_options),
        class_options=list(view.class_options),
    )


@rules_router.get(
    "/decks/{deck_id}/shared-rules",
    operation_id="shared_rules",
    response_model=SharedRulesOut,
)
def shared_rules(deck_id: DeckId) -> SharedRulesOut:
    """Return the deck's general rules, its rule suggestions and its groups."""
    return _page(deck_id)


@rules_router.put(
    "/decks/{deck_id}/shared-rules/{rule_id}",
    operation_id="edit_shared_rule",
    response_model=SharedRulesOut,
)
def edit_shared_rule(
    deck_id: DeckId, rule_id: RuleId, body: EditRuleIn
) -> SharedRulesOut:
    """Change whom a rule applies to and its lines' counts; a refusal says why."""
    counts = {c.index: c.count for c in body.counts}
    messages = services.edit_shared_rule(deck_id, rule_id, _who(body), counts)
    if messages:
        raise ValueError(" ".join(messages))
    return _page(deck_id)


@rules_router.post(
    "/decks/{deck_id}/shared-rules/reach",
    operation_id="shared_rule_reach",
    response_model=ReachedOut,
)
def shared_rule_reach(deck_id: DeckId, body: ReachIn) -> ReachedOut:
    """Return the legal heroes a condition matches, before it is saved."""
    return ReachedOut(heroes=list(services.reach_of(deck_id, _who(body))))


@rules_router.post(
    "/decks/{deck_id}/shared-rules/{rule_id}/move",
    operation_id="move_shared_rule",
    response_model=SharedRulesOut,
)
def move_shared_rule(
    deck_id: DeckId, rule_id: RuleId, body: MoveRuleIn
) -> SharedRulesOut:
    """Move a rule one place up or down in the general order."""
    services.move_rule(deck_id, rule_id, body.step)
    return _page(deck_id)


@rules_router.delete(
    "/decks/{deck_id}/shared-rules/{rule_id}",
    operation_id="delete_shared_rule",
    response_model=SharedRulesOut,
)
def delete_shared_rule(deck_id: DeckId, rule_id: RuleId) -> SharedRulesOut:
    """Delete a rule (and its switches and acknowledgments)."""
    services.delete_shared_rule(deck_id, rule_id)
    return _page(deck_id)


@rules_router.put(
    "/decks/{deck_id}/shared-rules/{rule_id}/plans",
    operation_id="set_shared_rule_on",
    response_model=SharedRulesOut,
)
def set_shared_rule_on(
    deck_id: DeckId, rule_id: RuleId, body: RulePlanIn
) -> SharedRulesOut:
    """Switch a rule on or off in one matchup."""
    services.set_shared_rule_enabled(deck_id, body.plan.key(), rule_id, enabled=body.on)
    return _page(deck_id)


@rules_router.post(
    "/decks/{deck_id}/groups", operation_id="add_group", response_model=SharedRulesOut
)
def add_group(deck_id: DeckId, body: GroupIn) -> SharedRulesOut:
    """Make a group (an opponent tag) of the heroes."""
    services.add_opponent_tag(deck_id, body.name, body.heroes)
    return _page(deck_id)


@rules_router.put(
    "/decks/{deck_id}/groups/{name}/heroes",
    operation_id="set_group_heroes",
    response_model=SharedRulesOut,
)
def set_group_heroes(
    deck_id: DeckId, name: GroupName, body: GroupHeroesIn
) -> SharedRulesOut:
    """Give the group exactly these heroes; with none the group is gone."""
    services.set_opponent_heroes(deck_id, name, body.heroes)
    return _page(deck_id)


@rules_router.put(
    "/decks/{deck_id}/groups/{name}/name",
    operation_id="rename_group",
    response_model=SharedRulesOut,
)
def rename_group(deck_id: DeckId, name: GroupName, body: GroupNameIn) -> SharedRulesOut:
    """Rename a group on its heroes and in every rule that names it."""
    services.rename_opponent_tag(deck_id, name, body.name)
    return _page(deck_id)


def _side(side: suggestion_views.SideView) -> SideOut:
    return SideOut.model_validate(
        {
            "outs": side.result.outs,
            "ins": side.result.ins,
            "match_deck_count": side.result.match_deck_count,
            "new_flags": [
                NewFlagOut(level=level, message=message)
                for level, message in side.new_flags
            ],
        }
    )


@rules_router.post(
    "/decks/{deck_id}/suggestions/preview",
    operation_id="preview_suggestion",
    response_model=PreviewOut,
)
def preview_suggestion(deck_id: DeckId, body: PreviewIn, store: Drafts) -> PreviewOut:
    """Show what accepting the suggestion would change; nothing is saved."""
    found = services.preview_by_key(deck_id, body.key, new_rule_id(), body.tag_name)
    if found is None:
        msg = "That suggestion is gone: the rules changed."
        raise NotSuggestedError(msg)
    shown, view = found
    draft = store.add(PreviewDraft(deck_id, shown))
    return PreviewOut(
        draft=draft,
        title=view.title,
        caption=view.caption,
        blocked=view.blocked,
        entries=[
            EntryOut(
                plan=PlanOut.model_validate(e.plan),
                label=e.label,
                in_pattern=e.in_pattern,
                default_keep=e.default_keep,
                now=_side(e.now),
                after=_side(e.after),
            )
            for e in view.entries
        ],
    )


@rules_router.post(
    "/decks/{deck_id}/suggestions/apply",
    operation_id="apply_suggestion",
    response_model=SharedRulesOut,
)
def apply_suggestion(deck_id: DeckId, body: ApplyIn, store: Drafts) -> SharedRulesOut:
    """Apply a previewed suggestion; the listed matchups are kept as they are."""
    draft = store.get(body.draft, PreviewDraft)
    if draft.deck_id != deck_id:
        msg = "That preview belongs to another deck."
        raise DraftNotFoundError(msg)
    services.apply_suggestion(
        deck_id, draft.preview, frozenset(p.key() for p in body.keep)
    )
    store.remove(body.draft)
    return _page(deck_id)
