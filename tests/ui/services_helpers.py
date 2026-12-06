"""Shared constants and builders of the UI service tests."""

import dataclasses
import datetime as dt
from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import AddCut, ConcreteSwap, HeroScope, Rule
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from fab_sideboard_companion.ui import rule_views, services
from tests.factories import FILLERS, SIDE_FILLERS, clean_decklist, sage_decklist

if TYPE_CHECKING:
    import pytest

    from fab_sideboard_companion.ui import matchup_views


LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
"""The placeholder deck link of the sample card list txt (``conftest``)."""


HERO = CardKey("Dorinthea Ironsong")


SINK = CardKey("Sink Below", Pitch.RED)


DORINTHEA = CardKey("Dorinthea Ironsong")


KAYO_NAME = "Kayo, Armed and Dangerous"


DORI_NAME = "Dorinthea Ironsong"


KANO_NAME = "Kano"


SCURV_NAME = "Scurv, Stowaway"


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


def _sage_deck(library: services.core.Library) -> int:
    """Save the legal SAGE deck (``library`` is ``sage_library``); return its id."""
    with get_session(library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Young",
            deck_format=Format.SAGE,
            decklist=sage_decklist(library.cards),
            card_db_version="sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def _banned(
    monkeypatch: pytest.MonkeyPatch,
    library: services.core.Library,
    hero: str,
    fmt: Format,
) -> None:
    """Ban ``hero`` in ``fmt``, as new card data could."""
    cards = {card.key: card for card in library.cards}
    key = CardKey(hero)
    banned = cards[key].banned | {fmt: True}
    cards[key] = cards[key].model_copy(update={"banned": banned})
    changed = CardDatabase(cards, version=library.cards.version)
    found = services.core.Library(library.engine, changed)
    monkeypatch.setattr(services.core, "library", lambda: found)


def import_new(text: str, **confirm: object) -> int:
    """Parse, stage as a new deck and confirm; return the deck id."""
    parsed = services.importing.parse_inputs(text, None)
    staged = services.stage_sync(parsed, NEW_DECK)
    choice = confirm.get("loadout_choice")
    result = services.confirm_sync(
        staged, loadout_choice=choice if isinstance(choice, Counter) else None
    )
    assert result.is_new
    return result.deck_id


def tag_rule_draft(name: str = "", tag: str = "aggro") -> rule_views.RuleDraft:
    draft = rule_views.RuleDraft(name=name, opponent_tags=(tag,))
    draft = rule_views.add_action(draft, "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rule_views.AddCutDraft)
    return rule_views.replace_action(draft, dataclasses.replace(action, key=SINK))


BRAVO_NAME = "Bravo, Star of the Show"


HERO_RULE_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


OWN_HERO_RULE = "01968a2e-4c1d-7a3b-9f00-0123456789cc"


def _hero_rule(rule_id: str, hero: str, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        scope=HeroScope(hero=CardKey(hero)),
        actions=(AddCut(key=SINK, delta=1),),
        priority=priority,
    )


def _store(library: services.core.Library, deck_id: int, *rules: Rule) -> None:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        for rule in rules:
            plans.save_rule(session, deck, rule)
        session.commit()


def _warn(library: services.core.Library, deck_id: int, hero: str) -> None:
    """Give the hero's clean-deck matchup one warning (a pitch-curve swap)."""
    rule = Rule(
        id=HERO_RULE_A,
        scope=HeroScope(hero=CardKey(hero)),
        actions=(ConcreteSwap.of({FILLERS[0]: 1}, {SIDE_FILLERS[1]: 1}),),
        priority=0,
    )
    _store(library, deck_id, rule)


def _general_ids(deck_id: int, count: int) -> list[str]:
    for name in ("A", "B")[:count]:
        services.save_rule(deck_id, tag_rule_draft(name), None)
    return [r.rule_id for r in services.rules_tab(deck_id)]


BEFORE_RELEASES = dt.date(2026, 12, 1)


def _clean_deck_in(library: services.core.Library) -> int:
    with get_session(library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Gravy",
            deck_format=Format.CC,
            decklist=clean_decklist(library.cards),
            card_db_version=library.cards.version or "sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def _on(monkeypatch: pytest.MonkeyPatch, day: dt.date) -> None:
    monkeypatch.setattr(services.core, "today", lambda: day)


def _tab(deck_id: int) -> matchup_views.MatchupsTabView:
    view = services.matchups_tab(deck_id)
    assert view is not None
    return view


def _hero_draft(name: str = "") -> rule_views.RuleDraft:
    """Return a hero draft: no condition, one add/cut action."""
    draft = rule_views.add_action(rule_views.RuleDraft(name=name), "add_cut")
    action = draft.actions[0]
    assert isinstance(action, rule_views.AddCutDraft)
    return rule_views.replace_action(draft, dataclasses.replace(action, key=SINK))


def _hero_ids(deck_id: int, plan: PlanKey) -> list[str]:
    return [r.rule_id for r in services.matchup_rules(deck_id, plan).hero_rules]


def lose_cards(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library, *keys: CardKey
) -> None:
    """Switch the services to card data without ``keys`` (same version)."""
    cards = CardDatabase(
        {c.key: c for c in library.cards if c.key not in keys},
        version=library.cards.version,
    )
    monkeypatch.setattr(
        services.core, "library", lambda: services.core.Library(library.engine, cards)
    )
