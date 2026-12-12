"""Tests of the update service: a new export staged into the open deck."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.importers import ImportFailedError
from tests.services.services_helpers import import_new

if TYPE_CHECKING:
    from collections.abc import Callable


def _entry(text: str) -> list[object]:
    return [{"text": text, "size": len(text.encode())}]


def _deck(text_export: Callable[..., str]) -> int:
    return import_new(text_export())


def _fewer_sinks(text_export: Callable[..., str]) -> str:
    return text_export().replace("3x Sink Below", "2x Sink Below")


@pytest.mark.usefixtures("tmp_sample_library")
def test_other_hero_is_refused(text_export: Callable[..., str]) -> None:
    deck_id = _deck(text_export)
    other = text_export().replace("Dorinthea Ironsong", "Kayo, Armed and Dangerous")
    with pytest.raises(SyncError, match="can't change a deck's hero"):
        services.update_stage(deck_id, _entry(other))


@pytest.mark.usefixtures("tmp_sample_library")
def test_empty_box_is_refused(text_export: Callable[..., str]) -> None:
    deck_id = _deck(text_export)
    with pytest.raises(ImportFailedError, match="Drop or paste"):
        services.update_stage(deck_id, [])


@pytest.mark.usefixtures("tmp_sample_library")
def test_view_lists_changes(text_export: Callable[..., str]) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    view = services.update_view(draft)
    assert not view.no_changes
    assert view.sources == "Card list txt only"
    assert view.hero == "Dorinthea Ironsong"
    assert [group.title for group in view.groups] == ["Count changes"]
    assert "Sink Below" in view.groups[0].lines[0]
    assert view.splits == ()
    assert len(view.log) > 0


@pytest.mark.usefixtures("tmp_sample_library")
def test_same_export_is_no_change(text_export: Callable[..., str]) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(text_export()))
    assert services.update_view(draft).no_changes
    done = services.update_confirm(draft)
    assert not done.confirmed.version_added
    assert not done.confirmed.pending


@pytest.mark.usefixtures("tmp_sample_library")
def test_set_split_stages_again(text_export: Callable[..., str]) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    again = services.update_set_split(draft, PdfSplitMode.INFER)
    assert again.parsed is draft.parsed
    assert again.staged.decklist == draft.staged.decklist


@pytest.mark.usefixtures("tmp_sample_library")
def test_confirm_saves_a_deck_without_matchups_at_once(
    text_export: Callable[..., str],
) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    done = services.update_confirm(draft)
    assert done.confirmed.version_added
    assert not done.confirmed.pending
    assert not done.matchups_waiting


@pytest.mark.usefixtures("tmp_sample_library")
def test_confirm_pending_and_stage_refused_while_pending(
    text_export: Callable[..., str],
) -> None:
    deck_id = _deck(text_export)
    tab = services.matchups_tab(deck_id)
    assert tab is not None
    services.create_matchup(deck_id, tab.not_started[0].hero)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    done = services.update_confirm(draft)
    assert done.confirmed.pending
    with pytest.raises(ReviewPendingError):
        services.update_stage(deck_id, _entry(text_export()))
