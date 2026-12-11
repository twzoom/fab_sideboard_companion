"""Tests for the change review: view, services and the screen."""

import dataclasses
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion import services, ui
from fab_sideboard_companion.changes import review
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import (
    Choice,
    FixKind,
    FlagLevel,
    PdfSplitMode,
    Pitch,
)
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.services.core import _session
from fab_sideboard_companion.services.views.review_views import (
    CauseView,
    MatchupRow,
    ReviewView,
)
from fab_sideboard_companion.store import pending, plans, repo
from fab_sideboard_companion.store.db import get_engine
from fab_sideboard_companion.ui import state
from tests.factories import cut
from tests.ui.app_helpers import SWAP, hold_matchups, matchup_names, pdf_with

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.preserve import (
        Choices,
        PreserveInputs,
        PreserveResult,
    )
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup

APP = Path(ui.__file__).parent / "app.py"
SINK = CardKey("Sink Below", Pitch.RED)
TIMEOUT = 60


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


@pytest.fixture
def sample_app(monkeypatch: pytest.MonkeyPatch, db: CardDatabase) -> None:
    """Run the services and the app on the tmp database with the sample cards."""
    monkeypatch.setattr(
        services.core,
        "library",
        lambda: services.core.Library(get_engine(services.db_path()), db),
    )
    services.open_library()


def _moved(staged_list: DeckList, db: CardDatabase) -> DeckList:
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


@pytest.fixture
def pending_deck(
    sample_app: None, db: CardDatabase, text_export: Callable[..., str]
) -> int:
    """Return a deck with one matchup and a sync (a card moved) waiting for review."""
    created = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    )
    deck_id = created.deck_id
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    services.create_matchup(deck_id, tab.not_started[0].hero)
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(deck_id)
    )
    result = services.confirm_sync(staged, _moved(staged.decklist, db))
    assert result.pending
    return deck_id


def _main_sinks(deck_id: int) -> int:
    """Return the copies of Sink Below in the saved deck's main zone."""
    main = services.deck_view(deck_id).zones[0]
    return next(line.count for line in main.lines if line.key == SINK)


def _view(deck_id: int) -> ReviewView:
    view = services.review_view(deck_id)
    assert view is not None
    return view


def _moved_cause(view: ReviewView) -> CauseView:
    return next(c for c in view.causes if c.title.startswith("Moved"))


def test_a_sync_that_changes_a_matchup_is_stored_pending(
    pending_deck: int,
) -> None:
    assert services.deck_view(pending_deck).review_pending
    (row,) = services.list_decks()
    assert row.review_pending
    # nothing of the deck changed: still three Sink Below in main
    assert _main_sinks(pending_deck) == 3


def test_a_sync_without_a_matchup_change_applies_at_once(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    ).deck_id
    again = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(deck_id)
    )
    result = services.confirm_sync(again)
    assert not result.pending
    assert not services.deck_view(deck_id).review_pending
    assert services.review_view(deck_id) is None


def test_causes_and_defaults(pending_deck: int) -> None:
    view = _view(pending_deck)
    assert view.can_apply
    cause = _moved_cause(view)
    assert cause.default is Choice.PRESERVE
    (row,) = cause.rows
    assert row.offered == (Choice.FOLLOW, Choice.PRESERVE)
    assert row.chosen is Choice.PRESERVE
    assert "Sink Below (red)" in cause.title
    assert row.change
    assert view.preserving == 1


def test_review_choices_are_saved(pending_deck: int) -> None:
    cause = _moved_cause(_view(pending_deck))
    services.choose_all(pending_deck, cause.ref, Choice.FOLLOW)
    row = _moved_cause(_view(pending_deck)).rows[0]
    assert row.chosen is Choice.FOLLOW
    services.choose_matchup(pending_deck, cause.ref, row.plan, Choice.PRESERVE)
    assert _moved_cause(_view(pending_deck)).rows[0].chosen is Choice.PRESERVE


def test_an_unknown_cause_is_refused(pending_deck: int) -> None:
    with pytest.raises(ValueError, match="no cause"):
        services.choose_all(pending_deck, "nope", Choice.FOLLOW)


def test_apply_review_writes_the_sync(pending_deck: int) -> None:
    result = services.apply_review(pending_deck)
    assert result.deck_id == pending_deck
    assert not services.deck_view(pending_deck).review_pending
    assert services.review_view(pending_deck) is None
    assert _main_sinks(pending_deck) == 2


def test_discard_review_drops_the_stage(pending_deck: int) -> None:
    services.discard_review(pending_deck)
    assert not services.deck_view(pending_deck).review_pending
    assert _main_sinks(pending_deck) == 3


def test_a_second_sync_is_refused_while_a_review_is_pending(
    pending_deck: int, db: CardDatabase, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(pending_deck)
    )
    with pytest.raises(SyncError, match="pending review"):
        services.confirm_sync(staged, _moved(staged.decklist, db))


def test_applying_without_a_review_is_refused(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    deck_id = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    ).deck_id
    with pytest.raises(SyncError, match="no pending review"):
        services.apply_review(deck_id)


# --- The screen ----------------------------------------------------------------------


def _open(deck_id: int) -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.run()
    assert not app.exception, app.exception
    return app


def _click(app: AppTest, key: str) -> AppTest:
    app.button(key=key).click().run()
    assert not app.exception, app.exception
    return app


def test_change_review_flow(pending_deck: int) -> None:
    app = _open(pending_deck)
    assert any("Review pending" in m.value for m in app.markdown)
    app = _click(app, "cr_open")
    assert app.title[0].value.startswith("Review: ")
    (radio,) = [r for r in app.radio if r.key and r.key.startswith("cr_m_")]
    assert radio.value == "preserve"  # the stored value keeps the older word
    assert list(radio.options) == ["Apply", "Ignore"]
    labels = {b.label for b in app.button}
    assert {"Apply all", "Ignore all", "Finish review"} <= labels
    assert any("**Ignore** keeps the matchup" in c.value for c in app.caption)
    assert any(c.value.startswith("Apply: ") for c in app.caption)
    assert any(
        c.value.startswith("Nothing is saved to the deck until you finish")
        for c in app.caption
    )
    radio.set_value("follow").run()
    assert not app.exception, app.exception
    assert _view(pending_deck).causes[0].rows[0].chosen is Choice.FOLLOW
    app = _click(app, "cr_apply")
    assert app.success[0].value.startswith("Finished the review of")
    assert not services.deck_view(pending_deck).review_pending


def test_change_review_discard_asks_first(pending_deck: int) -> None:
    app = _click(_open(pending_deck), "cr_open")
    app = _click(app, "cr_discard")
    assert any("Discard this review?" in w.value for w in app.warning)
    app = _click(app, "cr_discard_keep")
    assert services.deck_view(pending_deck).review_pending
    app = _click(_click(app, "cr_discard"), "cr_discard_yes")
    assert not services.deck_view(pending_deck).review_pending
    assert app.info[0].value.startswith("Review discarded")


def test_change_review_without_a_review_falls_back_to_the_deck(
    pending_deck: int,
) -> None:
    app = _click(_open(pending_deck), "cr_open")
    services.discard_review(pending_deck)
    app.run()
    assert not app.exception, app.exception
    assert not any(t.value.startswith("Review: ") for t in app.title)


# --- Breaks and fixes ----------------------------------------------------------------

BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


@pytest.fixture
def broken_deck(
    sample_app: None, db: CardDatabase, text_export: Callable[..., str]
) -> int:
    """Return a deck whose pending sync moves a card and cuts one a rule names."""
    deck_id = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    ).deck_id
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    hero = tab.not_started[0].hero
    services.create_matchup(deck_id, hero)
    rule = Rule(
        id=RULE_ID,
        name="Cut Blood",
        scope=HeroScope(hero=CardKey(hero)),
        lines=(cut(BLOOD),),
        priority=0,
    )
    with _session() as session:
        plans.save_rule(session, repo.get_deck(session, deck_id), rule)
        session.commit()
    text = text_export().replace("2x Blood on Her Hands (yellow)\n", "")
    staged = services.stage_sync(
        services.importing.parse_inputs(text, None), SyncTarget(deck_id)
    )
    assert services.confirm_sync(staged, _moved(staged.decklist, db)).pending
    return deck_id


def test_a_cut_card_breaks_the_rule_and_a_fix_is_saved(broken_deck: int) -> None:
    (found,) = _view(broken_deck).breaks
    assert found.rule_id == RULE_ID
    assert "Blood on Her Hands (yellow)" in found.text
    assert found.chosen is None
    drop = next(o for o in found.fixes if o.kind is FixKind.DROP)
    services.choose_fix(broken_deck, RULE_ID, found.card, drop.kind, drop.card)
    assert _view(broken_deck).breaks[0].chosen == drop
    services.choose_fix(broken_deck, RULE_ID, found.card, None)
    assert _view(broken_deck).breaks[0].chosen is None


def test_an_offered_fix_must_exist(broken_deck: int) -> None:
    (found,) = _view(broken_deck).breaks
    with pytest.raises(ValueError, match="offers"):
        services.choose_fix(
            broken_deck, RULE_ID, found.card, FixKind.REPLACE, CardKey("Nothing")
        )


def test_apply_with_a_drop_fix_removes_the_rule(broken_deck: int) -> None:
    (found,) = _view(broken_deck).breaks
    drop = next(o for o in found.fixes if o.kind is FixKind.DROP)
    services.choose_fix(broken_deck, RULE_ID, found.card, drop.kind, drop.card)
    services.apply_review(broken_deck)
    with _session() as session:
        deck = repo.get_deck(session, broken_deck)
        assert RULE_ID not in {r.id for r in plans.list_rules(session, deck)}


# --- The view ------------------------------------------------------------------------


def _row(
    *, chosen: Choice, offered: tuple[Choice, ...], error: str | None
) -> MatchupRow:
    return MatchupRow(
        plan=PlanKey(CardKey("Hero")),
        label="Hero",
        change="x",
        offered=offered,
        chosen=chosen,
        error=error,
    )


def test_a_preserve_error_blocks_apply() -> None:
    both = (Choice.FOLLOW, Choice.PRESERVE)
    view = ReviewView(1, "Deck", blockers=("Hero: stuck",))
    assert not view.can_apply
    assert ReviewView(1, "Deck").can_apply
    assert not ReviewView(1, "Deck", problem="stale").can_apply
    assert _row(chosen=Choice.PRESERVE, offered=both, error="e").error == "e"


def test_follow_only_row_and_buttons() -> None:
    only = _row(chosen=Choice.FOLLOW, offered=(Choice.FOLLOW,), error=None)
    assert only.follow_only
    cause = CauseView("ref", "Title", Choice.FOLLOW, (only,))
    assert not cause.can_preserve_all


def test_preserving_a_move_keeps_the_matchup_result(
    sample_app: None, db: CardDatabase, text_export: Callable[..., str]
) -> None:
    """Ignore leaves the matchup's printed deck as it was."""
    deck_id = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    ).deck_id
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    hero = tab.not_started[0].hero
    services.create_matchup(deck_id, hero)

    def printed() -> object:
        page = services.matchup_page(deck_id, pk(hero))
        assert page is not None
        assert page.result is not None
        return page.result.full_deck

    before = printed()
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(deck_id)
    )
    assert services.confirm_sync(staged, _moved(staged.decklist, db)).pending
    assert printed() == before  # pending: the last approved state
    services.apply_review(deck_id)
    assert printed() == before  # Ignore (the default for a move) keeps it


# --- Errors on the screen ------------------------------------------------------------


def test_an_unreadable_review_offers_only_discard(pending_deck: int) -> None:
    with _session() as session:
        pending.replace_stage(session, repo.get_deck(session, pending_deck), "{")
        session.commit()
    assert _view(pending_deck).problem is not None
    app = _click(_open(pending_deck), "cr_open")
    assert app.error
    assert not [b for b in app.button if b.key == "cr_apply"]
    app = _click(app, "cr_discard_yes")
    assert not services.deck_view(pending_deck).review_pending


def test_a_preserve_error_disables_apply(
    pending_deck: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = review.preserve

    def failing(inputs: PreserveInputs, choices: Choices) -> tuple[PreserveResult, ...]:
        flag = Flag(FlagLevel.ERROR, "x", "stuck here", "s", "fp")
        return tuple(
            dataclasses.replace(result, error=flag) for result in real(inputs, choices)
        )

    monkeypatch.setattr(review, "preserve", failing)
    view = _view(pending_deck)
    assert not view.can_apply
    (row,) = _moved_cause(view).rows
    assert row.error == "stuck here"
    app = _click(_open(pending_deck), "cr_open")
    assert app.button(key="cr_apply").disabled
    assert any("stuck here" in e.value for e in app.error)
    with pytest.raises(SyncError, match="Ignore could not keep"):
        services.apply_review(pending_deck)
    services.choose_all(pending_deck, _moved_cause(view).ref, Choice.FOLLOW)
    assert _view(pending_deck).can_apply


def test_the_second_sync_into_a_pending_deck_names_the_review(
    pending_deck: int, db: CardDatabase, text_export: Callable[..., str]
) -> None:
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(pending_deck)
    )
    with pytest.raises(ReviewPendingError, match="finish or discard"):
        services.confirm_sync(staged, _moved(staged.decklist, db))


def test_apply_review_imports_the_held_matchups(
    pending_deck: int, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    hold_matchups(pending_deck, matchup_block("Gravy Bones", *SWAP))
    assert matchup_names(pending_deck) == [""]
    result = services.apply_review(pending_deck)
    assert result.matchups is not None
    assert [plan.hero.name for plan in result.matchups.created] == [
        "Gravy Bones, Shipwrecked Looter"
    ]
    assert matchup_names(pending_deck) == ["", "Gravy Bones"]


def test_discard_review_imports_nothing(
    pending_deck: int, matchup_block: Callable[..., FabraryMatchup]
) -> None:
    hold_matchups(pending_deck, matchup_block("Gravy Bones", *SWAP))
    services.discard_review(pending_deck)
    assert matchup_names(pending_deck) == [""]


def test_a_pending_infer_sync_holds_the_pdfs_matchups(
    sample_app: None,
    db: CardDatabase,
    text_export: Callable[..., str],
    matchup_block: Callable[..., FabraryMatchup],
) -> None:
    created = services.confirm_sync(
        services.stage_sync(
            services.importing.parse_inputs(text_export(), None), NEW_DECK
        )
    )
    deck_id = created.deck_id
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    services.create_matchup(deck_id, tab.not_started[0].hero)
    staged = services.stage_sync(
        services.importing.parse_inputs(text_export(), None), SyncTarget(deck_id)
    )
    infer = dataclasses.replace(staged, split_mode=PdfSplitMode.INFER)
    parsed = pdf_with(matchup_block("Gravy Bones", *SWAP), spares=True)
    result = services.confirm_sync(infer, _moved(staged.decklist, db), parsed=parsed)
    assert result.pending
    assert matchup_names(deck_id) == [""]  # only the matchup made by hand
    applied = services.apply_review(deck_id)
    assert applied.matchups is not None
    assert matchup_names(deck_id) == ["", "Gravy Bones"]
