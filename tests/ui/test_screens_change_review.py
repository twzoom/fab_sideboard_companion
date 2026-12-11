"""``AppTest`` tests of the change review screen."""

import dataclasses
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from streamlit.testing.v1 import AppTest

from fab_sideboard_companion import services, ui
from fab_sideboard_companion.changes import review
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.domain.enums import (
    Choice,
    FlagLevel,
)
from fab_sideboard_companion.domain.flags import Flag
from fab_sideboard_companion.services.core import _session
from fab_sideboard_companion.store import pending, repo
from fab_sideboard_companion.ui import state
from tests.services.services_helpers import moved_cause, review_of

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.preserve import (
        Choices,
        PreserveInputs,
        PreserveResult,
    )


APP = Path(ui.__file__).parent / "app.py"


TIMEOUT = 60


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
    assert review_of(pending_deck).causes[0].rows[0].chosen is Choice.FOLLOW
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


def test_an_unreadable_review_offers_only_discard(pending_deck: int) -> None:
    with _session() as session:
        pending.replace_stage(session, repo.get_deck(session, pending_deck), "{")
        session.commit()
    assert review_of(pending_deck).problem is not None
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
    view = review_of(pending_deck)
    assert not view.can_apply
    (row,) = moved_cause(view).rows
    assert row.error == "stuck here"
    app = _click(_open(pending_deck), "cr_open")
    assert app.button(key="cr_apply").disabled
    assert any("stuck here" in e.value for e in app.error)
    with pytest.raises(SyncError, match="Ignore could not keep"):
        services.apply_review(pending_deck)
    services.choose_all(pending_deck, moved_cause(view).ref, Choice.FOLLOW)
    assert review_of(pending_deck).can_apply
