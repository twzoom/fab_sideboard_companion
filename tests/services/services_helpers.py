"""Shared constants and builders of the services tests (also used by the UI tests)."""

import dataclasses
import datetime as dt
from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.changes import matchup_inbox
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    HeroScope,
    Rule,
    Side,
    new_rule_id,
    rule_order,
)
from fab_sideboard_companion.importers import InputKind, ParsedExports, input_kind
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    PdfCardLine,
    SheetColumn,
)
from fab_sideboard_companion.services.core import db_path
from fab_sideboard_companion.services.import_box import ImportItem
from fab_sideboard_companion.services.views import rule_views
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from tests.factories import (
    FILLERS,
    SIDE_FILLERS,
    clean_decklist,
    deck_swap,
    put,
    sage_decklist,
)

if TYPE_CHECKING:
    import pytest

    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.services.views import matchup_views
    from fab_sideboard_companion.services.views.review_views import (
        CauseView,
        ReviewView,
    )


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
    parsed = parse_text(text)
    staged = services.stage_sync(parsed, NEW_DECK)
    choice = confirm.get("loadout_choice")
    result = services.confirm_sync(
        staged, loadout_choice=choice if isinstance(choice, Counter) else None
    )
    assert result.is_new
    return result.deck_id


def tag_rule_draft(name: str = "", tag: str = "aggro") -> rule_views.RuleDraft:
    return rule_views.RuleDraft(
        name=name,
        opponent_tags=(tag,),
        lines=(rule_views.LineDraft(1, Side.REMOVE, key=SINK),),
        next_uid=2,
    )


BRAVO_NAME = "Bravo, Star of the Show"


HERO_RULE_A = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


OWN_HERO_RULE = "01968a2e-4c1d-7a3b-9f00-0123456789cc"


def _hero_rule(rule_id: str, hero: str, priority: int = 0) -> Rule:
    return Rule(
        id=rule_id,
        scope=HeroScope(hero=CardKey(hero)),
        lines=(put(SINK),),
        priority=priority,
    )


def _store(library: services.core.Library, deck_id: int, *rules: Rule) -> None:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        for rule in rules:
            plans.save_rule(session, deck, rule)
        session.commit()


def _warn(library: services.core.Library, deck_id: int, hero: str) -> None:
    """Give the hero's clean-deck matchup one warning (two stacking rules)."""
    rules = (
        Rule(
            id=rule_id,
            scope=HeroScope(hero=CardKey(hero)),
            lines=(*deck_swap({FILLERS[0]: 1}, {SIDE_FILLERS[0]: 1}),),
            priority=priority,
        )
        for priority, rule_id in enumerate((HERO_RULE_A, OWN_HERO_RULE))
    )
    _store(library, deck_id, *rules)


def create_matchup(deck_id: int, hero: str) -> None:
    """Create an empty matchup against ``hero``; ``ValueError`` when none can be made."""
    if not services.create_matchups(deck_id, [hero]):
        msg = f"{hero} is not a hero that can get a new matchup in this deck"
        raise ValueError(msg)


def general_rules(deck_id: int) -> list[Rule]:
    """Return the deck's general rules in rule order."""
    with get_session(services.core.library().engine) as session:
        rules = plans.list_rules(session, repo.get_deck(session, deck_id))
    return sorted((r for r in rules if r.hero is None), key=rule_order)


def hero_rules(deck_id: int, plan: PlanKey) -> list[Rule]:
    """Return the hero rules that are on in the matchup ``plan``, in rule order."""
    with get_session(services.core.library().engine) as session:
        deck = repo.get_deck(session, deck_id)
        rules = plans.list_rules(session, deck)
        (matchup,) = (m for m in plans.list_matchups(session, deck) if m.key == plan)
    return matchup.hero_rules(rules)


def _general_ids(deck_id: int, count: int) -> list[str]:
    for name in ("A", "B")[:count]:
        save_rule(deck_id, tag_rule_draft(name))
    return [r.id for r in general_rules(deck_id)]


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
    """Return a hero draft: no condition, one cut line."""
    return rule_views.RuleDraft(
        name=name,
        lines=(rule_views.LineDraft(1, Side.REMOVE, key=SINK),),
        next_uid=2,
    )


def _hero_ids(deck_id: int, plan: PlanKey) -> list[str]:
    return [r.id for r in hero_rules(deck_id, plan)]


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


BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)


PDF_SHEET = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]


SWAP = ((+1, SINK), (-1, BLOOD))


SPARES = [
    (1, "Anothos", SheetColumn.EQUIPMENT),
    (1, "Ball Breaker", SheetColumn.EQUIPMENT),
]


def pdf_with(*matchups: FabraryMatchup, spares: bool = False) -> ParsedExports:
    """Return the parsed registration pdf of the sample deck with ``matchups``."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(
            PDF_SHEET + (SPARES if spares else []), start=1
        )
    )
    hero = "Dorinthea Ironsong"
    return ParsedExports(
        text=None,
        pdf=FabraryPdfExport(hero=hero, lines=lines, matchups=matchups),
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=(Format.CC, Format.LL),
    )


def hold_matchups(deck_id: int, *matchups: FabraryMatchup) -> None:
    """Hold ``matchups`` for the deck as a pending sync does."""
    with get_session(get_engine(db_path())) as session:
        matchup_inbox.hold(session, repo.get_deck(session, deck_id), matchups)
        session.commit()


def matchup_names(deck_id: int) -> list[str]:
    """Return the Fabrary names of the deck's stored matchups."""
    with get_session(get_engine(db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        return sorted(m.fabrary_name or "" for m in plans.list_matchups(session, deck))


def review_of(deck_id: int) -> ReviewView:
    """Return the deck's pending review view (there must be one)."""
    view = services.review_view(deck_id)
    assert view is not None
    return view


def moved_cause(view: ReviewView) -> CauseView:
    return next(c for c in view.causes if c.title.startswith("Moved"))


def moved(staged_list: DeckList, db: CardDatabase) -> DeckList:
    """Return ``staged_list`` with one Sink Below moved from main to the sideboard."""
    main = Counter(staged_list.main)
    side = Counter(staged_list.side_cards)
    main[SINK] -= 1
    side[SINK] += 1
    return DeckList(
        staged_list.hero,
        db,
        main=main,
        side_cards=side,
        default_loadout=staged_list.default_loadout,
    )


def swap_deck(library: services.core.Library) -> int:
    """Save the clean deck with a matchup of three heroes, each swapping fillers.

    Each hero's own rule cuts the first filler and brings in the first side
    filler, so every one of those swaps repeats in three matchups.
    """
    deck_id = _clean_deck_in(library)
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        for number, name in enumerate((BRAVO_NAME, DORI_NAME, KAYO_NAME), 1):
            plans.create_matchup(session, deck, Matchup(hero=CardKey(name)))
            plans.save_rule(
                session,
                deck,
                Rule(
                    id=f"00000000-0000-4000-8000-{number:012d}",
                    scope=HeroScope(hero=CardKey(name)),
                    lines=deck_swap({FILLERS[0]: 1}, {SIDE_FILLERS[0]: 1}),
                    priority=0,
                ),
            )
        session.commit()
    return deck_id


def filler_tag_draft(name: str, tag: str = "aggro") -> rule_views.RuleDraft:
    """Return a draft of a rule for opponent tag ``tag`` that cuts the first filler."""
    return rule_views.RuleDraft(
        name=name,
        opponent_tags=(tag,),
        lines=(rule_views.LineDraft(1, Side.REMOVE, key=FILLERS[0]),),
        next_uid=2,
    )


def _living_legend_deck(
    monkeypatch: pytest.MonkeyPatch, library: services.core.Library, *heroes: str
) -> int:
    """Make only ``heroes`` Living Legends, legal in LL; save an LL deck; return its id."""
    cards = {
        card.key: card.model_copy(update={"living_legend": False})
        for card in library.cards
    }
    for name in heroes:
        key = CardKey(name)
        legal = cards[key].legality | {Format.LL: True}
        cards[key] = cards[key].model_copy(
            update={"living_legend": True, "legality": legal}
        )
    changed = CardDatabase(cards, version=library.cards.version)
    found = services.core.Library(library.engine, changed)
    monkeypatch.setattr(services.core, "library", lambda: found)
    with get_session(library.engine) as session:
        deck = repo.create_deck(
            session,
            name="Legends",
            deck_format=Format.LL,
            decklist=clean_decklist(changed),
            card_db_version=changed.version or "sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def parse_text(text: str) -> ParsedExports:
    """Read a pasted card list txt as the Import Deck page's box does."""
    item = ImportItem(InputKind.TEXT, None, len(text), text)
    return services.importing.parse_items((item,))


def parse_file(name: str, data: bytes) -> ParsedExports:
    """Read a dropped file as the Import Deck page's box does."""
    item = ImportItem(input_kind(data), name, len(data), data)
    return services.importing.parse_items((item,))


def save_rule(
    deck_id: int, draft: rule_views.RuleDraft, *, plan: PlanKey | None = None
) -> None:
    """Add the draft's rule last: a general one, or one of ``plan``'s hero.

    A hero rule is on in ``plan`` only and has no condition.
    """
    library = services.core.library()
    general = (
        draft if plan is None else dataclasses.replace(draft, opponent_tags=("any",))
    )
    built = rule_views.build_rule(
        general, rule_id=new_rule_id(), priority=0, cards=library.cards
    )
    assert isinstance(built, Rule), built
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        if plan is None:
            plans.add_rule_last(session, deck, built)
        else:
            rule = built.replace(scope=HeroScope(hero=plan.hero), condition=None)
            plans.add_hero_rule(session, deck, rule, plan)
        session.commit()
