"""Pure view builders of the rule suggestions; no Streamlit.

Texts are Markdown with card, tag and hero names escaped (``markup.label``).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never

from fab_sideboard_companion.domain.rules import TagSwap
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.engine.matching import rule_label
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    SharedCardTag,
    SharedOpponentTag,
)
from fab_sideboard_companion.ui import matchup_views
from fab_sideboard_companion.ui.markup import label

if TYPE_CHECKING:
    from collections.abc import Collection

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import TurnOrder
    from fab_sideboard_companion.domain.flags import FlagLevel
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.engine.suggestion_plan import (
        Preview,
        PreviewEntry,
        SuggestionPlan,
    )
    from fab_sideboard_companion.engine.suggestions import Suggestion


@dataclass(frozen=True)
class SuggestionRow:
    """One suggestion of the list; ``heroes`` is the line of its hero labels."""

    suggestion: Suggestion
    text: str
    heroes: str


@dataclass(frozen=True)
class SideView:
    """One side ("Now" or "With the rule") of a previewed matchup."""

    result: matchup_views.ResultView
    new_flags: tuple[tuple[FlagLevel, str], ...] = ()
    """Level and message of the open flags this side gains."""


@dataclass(frozen=True)
class EntryView:
    """A matchup of the preview page."""

    plan: PlanKey
    label: str
    in_pattern: bool
    default_keep: bool
    now: SideView
    after: SideView


@dataclass(frozen=True)
class PreviewView:
    """The preview page: ``preview`` is what Apply sends back."""

    preview: Preview
    title: str
    caption: str
    entries: tuple[EntryView, ...]
    blocked: str
    """A line naming the pattern heroes that keep their rules ("": none)."""


def _names(heroes: tuple[CardKey, ...], namer: HeroNamer) -> str:
    labels = (namer.label(hero.name) for hero in heroes)
    return ", ".join(label(name) for name in sorted(labels, key=str.casefold))


def _plan_names(plans: tuple[PlanKey, ...], namer: HeroNamer) -> str:
    ordered = sorted(plans, key=lambda p: (namer.sort_key(p.hero.name), p))
    return ", ".join(label(p.display(namer.label(p.hero.name))) for p in ordered)


def suggestion_text(suggestion: Suggestion, role_names: Collection[str] = ()) -> str:
    """Return what the suggestion offers; ``role_names``: the deck's (``tag_label``)."""
    match suggestion:
        case SharedOpponentTag():
            return (
                f"You bring in **{label(str(suggestion.card))}** against all "
                f"{len(suggestion.heroes)} heroes tagged "
                f"**{label(suggestion.tag)}**. Make it a general rule?"
            )
        case SharedCardTag():
            count = suggestion.action.count
            cut = tag_label(suggestion.cut_tag, role_names)
            add = tag_label(suggestion.add_tag, role_names)
            return (
                f"Every **{label(suggestion.tag)}** matchup cuts "
                f"**{label(cut)}** and adds **{label(add)}**. Replace those swaps "
                f"with one tag rule (-{count} {label(cut)}, +{count} {label(add)})?"
            )
        case MissingTag():
            return (
                f"**{label(str(suggestion.card))}** is brought in against "
                f"{len(suggestion.heroes)} heroes that share no tag. Tag them "
                "together?"
            )
        case _:
            assert_never(suggestion)


def suggestion_rows(
    suggestions: tuple[Suggestion, ...],
    namer: HeroNamer,
    role_names: Collection[str] = (),
) -> tuple[SuggestionRow, ...]:
    """Return the suggestions as list rows; ``role_names``: the deck's role tags."""
    return tuple(
        SuggestionRow(s, suggestion_text(s, role_names), _names(s.heroes, namer))
        for s in suggestions
    )


def rows_for_hero(rows: list[SuggestionRow], hero: str) -> list[SuggestionRow]:
    """Return the rows whose pattern includes the hero named ``hero``."""
    return [r for r in rows if any(key.name == hero for key in r.suggestion.heroes)]


def flag_text(row: SuggestionRow) -> str:
    """Return the text of a row shown as a matchup's info flag."""
    return f"Rule suggestion: {row.text}  \n:gray[{row.heroes}]"


def plan_title(plan: SuggestionPlan, role_names: Collection[str] = ()) -> str:
    """Return the preview page's heading (a missing tag's names no tag)."""
    rule = plan.rule
    condition = rule.condition
    tags = ", ".join(sorted(condition.opponent_tags)) if condition else ""
    action = rule.actions[0]
    what = rule_label(rule, role_names)
    if isinstance(action, TagSwap):
        cut = tag_label(action.cut_tag, role_names)
        add = tag_label(action.add_tag, role_names)
        what = f"-{action.count} {cut}, +{action.count} {add}"
    if isinstance(plan.suggestion, MissingTag):
        count = len(plan.suggestion.heroes)
        return label(f"Tag {count} heroes together, then: {what}")
    return label(f"New general rule: vs {tags}, {what}")


def _entry(
    entry: PreviewEntry,
    cards: CardDatabase,
    deck_default: TurnOrder,
    namer: HeroNamer,
) -> EntryView:
    seen = {f.fingerprint for f in entry.before.open_flags}
    return EntryView(
        plan=entry.plan,
        label=entry.plan.display(namer.label(entry.plan.hero.name)),
        in_pattern=entry.in_pattern,
        default_keep=entry.default_keep,
        now=SideView(matchup_views.result_view(entry.before, cards, deck_default)),
        after=SideView(
            matchup_views.result_view(entry.after, cards, deck_default),
            tuple(
                (f.level, f.message)
                for f in entry.after.open_flags
                if f.fingerprint not in seen
            ),
        ),
    )


def preview_view(
    preview: Preview, cards: CardDatabase, deck_default: TurnOrder, namer: HeroNamer
) -> PreviewView:
    """Return the preview page's view."""
    entries = sorted(
        (_entry(e, cards, deck_default, namer) for e in preview.entries),
        key=lambda e: (namer.sort_key(e.plan.hero.name), e.plan),
    )
    changing = len(entries)
    caption = f"{changing} matchup{' changes' if changing == 1 else 's change'}"
    if preview.unchanged:
        count = len(preview.unchanged)
        moves = "moves its" if count == 1 else "move their"
        caption += (
            f" · {count} {moves} swaps into the rule with no deck change "
            f"({_plan_names(preview.unchanged, namer)})"
        )
    blocked = ""
    if preview.blocked:
        blocked = (
            "Keep their rules, with the new rule off (another rule protects a "
            f"card it would swap): {_plan_names(preview.blocked, namer)}"
        )
    return PreviewView(
        preview, plan_title(preview.plan), caption, tuple(entries), blocked
    )
