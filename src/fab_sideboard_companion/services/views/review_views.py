"""Pure view of a pending change review: causes, matchups, breaks.

No store: ``build`` turns a ``changes.review.Review`` into the
plain data the web app's Review screen draws. Choices are the review's own
(``Review.choice_of``), so the view always shows what finishing the review would do.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.breaks import BreakKind
from fab_sideboard_companion.changes.causes import CauseKind
from fab_sideboard_companion.changes.core_suggestions import CoreWhy
from fab_sideboard_companion.changes.review import cause_ref
from fab_sideboard_companion.domain.decklist import DeckZone
from fab_sideboard_companion.domain.enums import Choice, FixKind
from fab_sideboard_companion.engine.matching import rule_label
from fab_sideboard_companion.services.views.matchup_views import changed_zones

if TYPE_CHECKING:
    from collections import Counter
    from collections.abc import Callable, Collection

    from fab_sideboard_companion.changes.breaks import Fix, RuleBreak
    from fab_sideboard_companion.changes.causes import Cause, MatchupChange
    from fab_sideboard_companion.changes.core_suggestions import CoreSuggestion
    from fab_sideboard_companion.changes.review import Review
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.matchup import PlanKey

_ZONE_TEXT: dict[DeckZone, str] = {
    DeckZone.MAIN: "main",
    DeckZone.SIDE_CARDS: "sideboard",
    DeckZone.DEFAULT_LOADOUT: "main-deck equipment",
    DeckZone.SIDE_EQUIPMENT: "sideboard equipment",
    DeckZone.DEMI_HEROES: "Demi-Heroes",
}

_KIND_TITLES: dict[CauseKind, str] = {
    CauseKind.LOADOUT: "Default loadout changed",
    CauseKind.MOVED: "Moved between main and sideboard",
    CauseKind.ADDED: "Added to the main deck",
    CauseKind.CUT: "Cut from the main deck",
    CauseKind.COUNT_CHANGED: "Main-deck count changed",
    CauseKind.SIDEBOARD: "Sideboard change",
    CauseKind.ILLEGAL: "Removed: not legal in the format",
}


@dataclass(frozen=True)
class FixOption:
    """One offered fix: what is stored is its kind and replacement card."""

    kind: FixKind
    card: CardKey | None
    text: str


@dataclass(frozen=True)
class BreakView:
    """A rule the sync newly breaks, with its fixes and the chosen one."""

    rule_id: str
    card: CardKey
    text: str
    fixes: tuple[FixOption, ...]
    chosen: FixOption | None
    """The applied fix; ``None``: no fix, the rule stays broken."""
    heroes: tuple[str, ...]


@dataclass(frozen=True)
class MatchupRow:
    """One matchup under a cause: before and after, offered and chosen."""

    plan: PlanKey
    label: str
    change: str
    """What Apply does here: this cause's effect on the match deck and loadout."""
    offered: tuple[Choice, ...]
    chosen: Choice
    error: str | None = None
    """Ignore could not keep the result: switch to Apply to finish."""

    @property
    def follow_only(self) -> bool:
        """Whether Ignore is not offered here."""
        return Choice.PRESERVE not in self.offered


@dataclass(frozen=True)
class CauseView:
    """One cause with the matchups it affects."""

    ref: str
    title: str
    default: Choice
    rows: tuple[MatchupRow, ...]

    @property
    def can_preserve_all(self) -> bool:
        """Whether any row offers Ignore."""
        return any(not row.follow_only for row in self.rows)


@dataclass(frozen=True)
class CoreRow:
    """A suggested core lock: ``core`` is whether the card ends core when finished."""

    card: CardKey
    core: bool
    why: str


@dataclass(frozen=True)
class ReviewView:
    """Everything the review screen shows; ``problem`` replaces the rest."""

    deck_id: int
    name: str
    changes: tuple[str, ...] = ()
    breaks: tuple[BreakView, ...] = ()
    causes: tuple[CauseView, ...] = ()
    matchups: int = 0
    preserving: int = 0
    blockers: tuple[str, ...] = ()
    problem: str | None = None
    core: tuple[CoreRow, ...] = ()

    @property
    def can_apply(self) -> bool:
        """Whether the review can be finished (no problem, no Ignore error)."""
        return self.problem is None and not self.blockers


def problem_view(deck_id: int, name: str, problem: str) -> ReviewView:
    """Return a view that only says why the review can't be shown."""
    return ReviewView(deck_id, name, problem=problem)


def _cards(key: CardKey, count: int) -> str:
    return f"{count} {key}"


def _list(counts: Counter[CardKey]) -> str:
    return ", ".join(_cards(key, n) for key, n in sorted(counts.items())) or "nothing"


def cause_title(cause: Cause) -> str:
    """Return the cause's heading: its kind and the cards and zones it changes."""
    if cause.kind is CauseKind.MOVED:
        parts = [
            f"{d.key} x{abs(d.delta)} {'to sideboard' if d.delta < 0 else 'to main'}"
            for d in cause.deltas
            if d.zone is DeckZone.MAIN
        ]
    else:
        parts = [f"{d.key} {d.delta:+d} {_ZONE_TEXT[d.zone]}" for d in cause.deltas]
    if cause.loadout_choice is not None:
        parts.append("saved loadout choice changed")
    detail = ", ".join(parts)
    title = _KIND_TITLES[cause.kind]
    return f"{title}: {detail}" if detail else title


def _effect(change: MatchupChange) -> str:
    """Return the cause's effect on the matchup: cards out and in, loadout rows."""
    before = change.before.resolved.config
    after = change.after.resolved.config
    outs, ins = (
        before.match_deck - after.match_deck,
        after.match_deck - before.match_deck,
    )
    parts = []
    if outs or ins:
        parts.append(f"Out: {_list(outs)} · In: {_list(ins)}")
    zones = changed_zones(before.loadout, after.loadout)
    if zones:
        parts.append(f"loadout: {', '.join(zones)}")
    return " · ".join(parts) or "no change to the deck"


def _row(
    review: Review,
    cause: Cause,
    change: MatchupChange,
    label_of: Callable[[str], str],
    errors: dict[PlanKey, str],
) -> MatchupRow:
    plan = change.before.matchup.key
    chosen = review.choice_of(cause, plan)
    return MatchupRow(
        plan=plan,
        label=plan.display(label_of(plan.hero.name)),
        change=_effect(change),
        offered=review.report.choices_for(cause, plan),
        chosen=chosen,
        error=errors.get(plan) if chosen is Choice.PRESERVE else None,
    )


def _fix_text(fix: Fix) -> str:
    match fix.kind:
        case FixKind.REPLACE:
            return f"Replace with {fix.card}"
        case FixKind.CLAMP:
            return "Ask only for the copies left"
        case FixKind.FILL:
            return f"Ask for the copies left and fill the gap with {fix.card}"
        case FixKind.DROP:
            return "Drop the rule"


def _option(fix: Fix) -> FixOption:
    return FixOption(fix.kind, fix.card, _fix_text(fix))


def _break_text(found: RuleBreak, role_names: Collection[str]) -> str:
    match found.kind:
        case BreakKind.CUT:
            why = "was cut from the decklist"
        case BreakKind.ILLEGAL:
            why = "is not legal in the deck's format"
        case BreakKind.SHORT:
            why = f"has {found.available} copies left, the rule asks for {found.asked}"
    return f"{rule_label(found.rule, role_names)}: {found.card} {why}"


def _break_view(
    review: Review, found: RuleBreak, label_of: Callable[[str], str]
) -> BreakView:
    options = tuple(_option(fix) for fix in found.fixes)
    applied = next(
        (
            a
            for a in review.fixes
            if a.rule.id == found.rule.id and a.card == found.card
        ),
        None,
    )
    chosen = None
    if applied is not None:
        chosen = next(
            (
                o
                for o in options
                if o.kind is applied.fix.kind and o.card == applied.fix.card
            ),
            None,
        )
    return BreakView(
        rule_id=found.rule.id,
        card=found.card,
        text=_break_text(found, review.analysis.tags.role_tag_names),
        fixes=options,
        chosen=chosen,
        heroes=tuple(plan.display(label_of(plan.hero.name)) for plan in found.plans),
    )


def _core_row(
    review: Review, suggestion: CoreSuggestion, label_of: Callable[[str], str]
) -> CoreRow:
    why = {
        CoreWhy.NEW: "new in the main deck, no matchup boards it",
        CoreWhy.UNTOUCHED: "no matchup boards it in or out any more",
        CoreWhy.BOARDED: "boarded in against "
        + ", ".join(label_of(hero.name) for hero in suggestion.heroes),
    }[suggestion.why]
    return CoreRow(suggestion.key, review.core_of(suggestion), why)


def build(review: Review, name: str, label_of: Callable[[str], str]) -> ReviewView:
    """Return the review screen's data for ``review``."""
    errors = {
        result.plan: result.error.message
        for result in review.preserved
        if result.error is not None
    }
    causes = tuple(
        CauseView(
            ref=cause_ref(effect.cause),
            title=cause_title(effect.cause),
            default=effect.cause.default_choice,
            rows=tuple(
                _row(review, effect.cause, change, label_of, errors)
                for change in effect.matchups
            ),
        )
        for effect in review.analysis.causes
        if effect.matchups
    )
    final: dict[PlanKey, Choice] = {}
    for view in causes:
        for row in view.rows:
            if final.get(row.plan) is not Choice.PRESERVE:
                final[row.plan] = row.chosen
    blockers = tuple(
        f"{plan.display(label_of(plan.hero.name))}: {message}"
        for plan, message in errors.items()
    )
    return ReviewView(
        deck_id=review.deck_id,
        name=name,
        changes=review.staged.deck_changes(),
        breaks=tuple(_break_view(review, b, label_of) for b in review.offered),
        causes=causes,
        matchups=len(review.analysis.reviewed),
        preserving=sum(1 for c in final.values() if c is Choice.PRESERVE),
        blockers=blockers,
        core=tuple(_core_row(review, s, label_of) for s in review.core),
    )
