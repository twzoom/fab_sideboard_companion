"""Pure view builders of the rule suggestions.

Texts are plain: the UI escapes them. A suggestion's text is a tuple of
``Span``: the bold parts (card and tag names) are marked, not written as Markdown.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never, cast

from fab_sideboard_companion.domain.rules import Side
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.engine.matching import rule_label
from fab_sideboard_companion.engine.suggestions import (
    MissingTag,
    RepeatedSwap,
    SharedCardTag,
    SharedOpponentTag,
)
from fab_sideboard_companion.services.views import matchup_views

if TYPE_CHECKING:
    from collections.abc import Collection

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
class Span:
    """A piece of a suggestion's text; ``strong`` ones are shown bold."""

    text: str
    strong: bool = False


@dataclass(frozen=True)
class SuggestionRow:
    """One suggestion of the list; ``heroes`` is the line of its hero labels."""

    suggestion: Suggestion
    text: tuple[Span, ...]
    heroes: str

    @property
    def key(self) -> str:
        """The suggestion's pattern key (``suggestion_key``)."""
        return suggestion_key(self.suggestion)


@dataclass(frozen=True)
class Offer:
    """One way to accept an entry.

    A dismissal stores ``dismiss_key``; the offer is dismissed when that or
    ``row.key`` is stored.
    """

    row: SuggestionRow
    dismiss_key: str


@dataclass(frozen=True)
class SuggestionEntry:
    """What the list shows once: one offer, or two ways for the same swap.

    ``text`` names what both offers share; a lone offer shows its row's text.
    """

    text: tuple[Span, ...]
    offers: tuple[Offer, ...]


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
    return ", ".join(sorted(labels, key=str.casefold))


def _plan_names(plans: tuple[PlanKey, ...], namer: HeroNamer) -> str:
    ordered = sorted(plans, key=lambda p: (namer.sort_key(p.hero.name), p))
    return ", ".join(p.display(namer.label(p.hero.name)) for p in ordered)


def suggestion_text(
    suggestion: Suggestion, role_names: Collection[str] = ()
) -> tuple[Span, ...]:
    """Return what the suggestion offers; ``role_names``: the deck's (``tag_label``)."""
    match suggestion:
        case SharedOpponentTag():
            return (
                Span("You bring in "),
                Span(str(suggestion.card), strong=True),
                Span(f" against all {len(suggestion.heroes)} heroes tagged "),
                Span(suggestion.tag, strong=True),
                Span(". Make it one rule?"),
            )
        case SharedCardTag():
            count = suggestion.lines[0].count
            cut = tag_label(suggestion.cut_tag, role_names)
            add = tag_label(suggestion.add_tag, role_names)
            return (
                Span("Every "),
                Span(suggestion.tag, strong=True),
                Span(" matchup cuts "),
                Span(cut, strong=True),
                Span(" and adds "),
                Span(add, strong=True),
                Span(
                    ". Replace those swaps with one tag rule "
                    f"(-{count} {cut}, +{count} {add})?"
                ),
            )
        case MissingTag():
            return (
                Span(str(suggestion.card), strong=True),
                Span(
                    f" is brought in against {len(suggestion.heroes)} heroes that "
                    "share no tag. Tag them together?"
                ),
            )
        case RepeatedSwap():
            verb = "bring in" if suggestion.side is Side.ADD else "take out"
            return (
                Span(f"You {verb} {suggestion.count} "),
                Span(str(suggestion.card), strong=True),
                Span(f" in {len(suggestion.heroes)} matchups. Make it one rule?"),
            )
        case _:
            assert_never(suggestion)


def suggestion_key(suggestion: Suggestion) -> str:
    """Return a string that names the suggestion's pattern, for picking it again.

    It holds the kind, tags, card (name and pitch), side, count and heroes, so a
    changed pattern gives a new key; no two suggestions of a deck share one.
    """

    def card(key: CardKey) -> str:
        return f"{key.name}#{int(key.pitch)}"

    heroes = "\u001f".join(h.name for h in suggestion.heroes)
    match suggestion:
        case SharedOpponentTag():
            what = f"{suggestion.tag}|{card(suggestion.card)}"
        case SharedCardTag():
            what = f"{suggestion.tag}|{suggestion.cut_tag}|{suggestion.add_tag}"
        case MissingTag():
            what = card(suggestion.card)
        case RepeatedSwap():
            what = f"{card(suggestion.card)}|{suggestion.side}|{suggestion.count}"
        case _:
            assert_never(suggestion)
    return f"{type(suggestion).__name__}|{what}|{heroes}"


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


def _merged(tag: SuggestionRow, rule: SuggestionRow) -> SuggestionEntry:
    swap = cast("RepeatedSwap", rule.suggestion)
    text = (
        Span(f"You bring in {swap.count} "),
        Span(str(swap.card), strong=True),
        Span(f" in {len(swap.heroes)} matchups whose heroes share no tag."),
    )
    # The tag suggestion's key holds no count: without it here, a changed count
    # would bring back only the rule.
    return SuggestionEntry(
        text, (Offer(rule, rule.key), Offer(tag, f"{tag.key}|{swap.count}"))
    )


def suggestion_entries(
    rows: tuple[SuggestionRow, ...],
) -> tuple[SuggestionEntry, ...]:
    """Return the entries of the list, in the rows' order.

    A missing tag and a repeated swap bringing in the same card against the same
    heroes are one entry, at the missing tag's place.
    """
    swaps = {
        (s.card, s.heroes): row
        for row in rows
        if isinstance(s := row.suggestion, RepeatedSwap) and s.side is Side.ADD
    }
    pairs = {
        row.key: swaps[s.card, s.heroes]
        for row in rows
        if isinstance(s := row.suggestion, MissingTag) and (s.card, s.heroes) in swaps
    }
    merged = {rule.key for rule in pairs.values()}
    return tuple(
        _merged(row, pairs[row.key])
        if row.key in pairs
        else SuggestionEntry(row.text, (Offer(row, row.key),))
        for row in rows
        if row.key not in merged
    )


def plan_title(plan: SuggestionPlan, role_names: Collection[str] = ()) -> str:
    """Return the preview page's heading (a missing tag's names no tag)."""
    rule = plan.rule
    condition = rule.condition
    tags = ", ".join(sorted(condition.opponent_tags)) if condition else ""
    what = rule_label(rule, role_names)
    if isinstance(plan.suggestion, MissingTag):
        count = len(plan.suggestion.heroes)
        return f"Tag {count} heroes together, then: {what}"
    if isinstance(plan.suggestion, RepeatedSwap):
        return f"Make it one rule: {what}"
    return f"New general rule: vs {tags}, {what}"


def _entry(
    entry: PreviewEntry,
    deck_default: TurnOrder,
    namer: HeroNamer,
) -> EntryView:
    seen = {f.fingerprint for f in entry.before.open_flags}
    return EntryView(
        plan=entry.plan,
        label=entry.plan.display(namer.label(entry.plan.hero.name)),
        in_pattern=entry.in_pattern,
        default_keep=entry.default_keep,
        now=SideView(matchup_views.result_view(entry.before, deck_default)),
        after=SideView(
            matchup_views.result_view(entry.after, deck_default),
            tuple(
                (f.level, f.message)
                for f in entry.after.open_flags
                if f.fingerprint not in seen
            ),
        ),
    )


def preview_view(
    preview: Preview, deck_default: TurnOrder, namer: HeroNamer
) -> PreviewView:
    """Return the preview page's view."""
    entries = sorted(
        (_entry(e, deck_default, namer) for e in preview.entries),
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
