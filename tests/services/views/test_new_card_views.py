"""Tests for the new sideboard card view builders."""

import datetime as dt
from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.hero_names import HeroAliases, HeroNamer
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import HeroScope, Rule, Side
from fab_sideboard_companion.engine.new_cards import PlanMatch, Reason
from fab_sideboard_companion.services.views import new_card_views, rule_views
from tests.factories import deck_swap, put

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

NEW = CardKey("Sink Below", Pitch.RED)
TWIN = CardKey("Fate Foreseen", Pitch.RED)
ZED, ABE = CardKey("Zed"), CardKey("Abe")


def reason(
    twin: CardKey | None = TWIN, name: str = "Plan", *, equips: bool = False
) -> Reason:
    rule = Rule(
        id="00000000-0000-4000-8000-000000000001",
        name=name,
        scope=HeroScope(hero=ZED),
        lines=(put(TWIN),),
        priority=0,
    )
    return Reason(rule, ("a", "b"), twin, equips=equips)


def test_reason_text_equips_or_brings_in() -> None:
    assert new_card_views.reason_text(reason(None)) == '"Plan" adds cards tagged a, b'
    assert new_card_views.reason_text(reason()) == (
        '"Plan" brings in Fate Foreseen (red), also tagged a, b'
    )
    assert new_card_views.reason_text(reason(equips=True)) == (
        '"Plan" equips Fate Foreseen (red), also tagged a, b'
    )


def test_matchups_sorted_by_label() -> None:
    namer = HeroNamer([], HeroAliases({}), dt.date(2026, 12, 3))
    matches = [
        PlanMatch(PlanKey(ZED), (reason(), reason(name="Other"))),
        PlanMatch(PlanKey(ABE), (reason(),)),
    ]

    view = new_card_views.card_view(NEW, matches, namer)

    assert [m.label for m in view.matchups] == ["Abe", "Zed"]
    assert len(view.matchups[1].reasons) == 2
    assert new_card_views.flag_text(NEW, view.matchups[1]).startswith(
        'New sideboard card Sink Below (red): "Plan" brings in'
    )


def test_draft_from_lines(card_db: CardDatabase) -> None:
    base = rule_views.RuleDraft(opponent_tags=("aggro",))
    draft = rule_views.draft_from_lines(deck_swap(ins={NEW: 2}), base)

    (line,) = draft.lines
    assert (line.key, line.count, line.side) == (NEW, 2, Side.ADD)
    assert draft.next_uid > line.uid
    built = rule_views.build_rule(
        draft,
        rule_id="00000000-0000-4000-8000-000000000002",
        priority=0,
        cards=card_db,
    )
    assert isinstance(built, Rule)
    assert built.lines == deck_swap(ins={NEW: 2})


def test_reason_text_shows_tag_labels() -> None:
    labeled = replace(reason(None), tags=("kw-conditional:go-again", "pitch:1"))
    assert new_card_views.reason_text(labeled) == (
        '"Plan" adds cards tagged go again (conditional), red'
    )
    assert new_card_views.reason_text(labeled, {"red"}) == (
        '"Plan" adds cards tagged go again (conditional), red (pitch:1)'
    )
