"""Pure view builders of the new sideboard card suggestions; no Streamlit.

``reason`` texts are plain: the screen escapes them (``markup.label`` in
captions, ``markup.plain`` in alerts).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.rules import ConcreteSwap
from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.engine.matching import rule_label

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Action
    from fab_sideboard_companion.engine.new_cards import PlanMatch, Reason


@dataclass(frozen=True)
class MatchupSuggestion:
    """A matchup suggested for a card; ``action`` prefills its new hero rule."""

    plan: PlanKey
    label: str
    reasons: tuple[str, ...]
    action: Action


@dataclass(frozen=True)
class NewCardView:
    """A new sideboard card and the matchups suggested for it, by label and plan."""

    key: CardKey
    matchups: tuple[MatchupSuggestion, ...]


def reason_text(reason: Reason, role_names: Collection[str] = ()) -> str:
    """Return why the reason's rule could use the card; ``role_names``: the deck's."""
    name = f'"{rule_label(reason.rule, role_names)}"'
    tags = ", ".join(tag_label(tag, role_names) for tag in reason.tags)
    if reason.twin is None:
        return f"{name} adds cards tagged {tags}"
    verb = "brings in" if isinstance(reason.action, ConcreteSwap) else "equips"
    return f"{name} {verb} {reason.twin}, also tagged {tags}"


def card_view(
    key: CardKey,
    matches: Iterable[PlanMatch],
    namer: HeroNamer,
    role_names: Collection[str] = (),
) -> NewCardView:
    """Return the view of one card's matches, sorted by hero label and plan."""
    found = sorted(
        matches, key=lambda match: (namer.sort_key(match.plan.hero.name), match.plan)
    )
    return NewCardView(
        key,
        tuple(
            MatchupSuggestion(
                match.plan,
                match.plan.display(namer.label(match.plan.hero.name)),
                tuple(reason_text(r, role_names) for r in match.reasons),
                match.reasons[0].action,
            )
            for match in found
        ),
    )


def flag_text(key: CardKey, suggestion: MatchupSuggestion) -> str:
    """Return the matchup page's info flag for ``key`` (plain text)."""
    return f"New sideboard card {key}: {'; '.join(suggestion.reasons)}."
