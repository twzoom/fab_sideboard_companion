"""Tests of the update service: a new export staged into the open deck."""

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.review import ReviewPendingError
from fab_sideboard_companion.changes.sync_stage import SplitOption, SyncError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PdfSplitMode, Pitch
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.services import updating
from fab_sideboard_companion.services.review_flow import with_side_edits
from tests.services.services_helpers import create_matchup, import_new

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.changes.sync_stage import StagedSync

SINK = CardKey("Sink Below", Pitch.RED)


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
    create_matchup(deck_id, tab.not_started[0].hero)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    done = services.update_confirm(draft)
    assert done.confirmed.pending
    with pytest.raises(ReviewPendingError):
        services.update_stage(deck_id, _entry(text_export()))


def _with_split(
    draft: services.UpdateDraft, mode: PdfSplitMode, other_side: int
) -> services.UpdateDraft:
    """Return ``draft`` as a PDF update whose other split moves Sink Below aside."""
    other = with_side_edits(draft.staged.decklist, {SINK: other_side})
    staged = replace(
        draft.staged,
        split_mode=mode,
        other_split=SplitOption(
            PdfSplitMode.INFER if mode is PdfSplitMode.KEEP else PdfSplitMode.KEEP,
            other,
        ),
    )
    return services.UpdateDraft(draft.parsed, staged)


@pytest.mark.usefixtures("tmp_sample_library")
def test_view_split_options_only_when_different(
    text_export: Callable[..., str],
) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    view = services.update_view(_with_split(draft, PdfSplitMode.KEEP, 1))
    assert [(s.mode, s.chosen) for s in view.splits] == [
        (PdfSplitMode.KEEP, True),
        (PdfSplitMode.INFER, False),
    ]
    assert [s.title for s in view.splits] == [
        "Keep my saved split",
        "Use Fabrary's split",
    ]
    assert view.splits[0].caption != view.splits[1].caption
    assert len(view.differences) == 1
    assert "Sink Below" in view.differences[0]
    swapped = services.update_view(_with_split(draft, PdfSplitMode.INFER, 1))
    assert [(s.mode, s.chosen) for s in swapped.splits] == [
        (PdfSplitMode.KEEP, False),
        (PdfSplitMode.INFER, True),
    ]
    assert services.update_view(draft).splits == ()


@pytest.mark.usefixtures("tmp_sample_library")
def test_pdf_without_matchups_keeps_the_saved_split(
    text_export: Callable[..., str],
) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    staged = replace(draft.staged, split_mode=PdfSplitMode.INFER)
    view = services.update_view(services.UpdateDraft(draft.parsed, staged))
    assert (
        view.split_kept_note == "The PDF has no matchups, so your saved split is kept."
    )


@pytest.mark.usefixtures("tmp_sample_library")
def test_a_new_fabrary_name_leaves_the_deck_name(
    text_export: Callable[..., str],
) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(text_export(name="Renamed")))
    view = services.update_view(draft)
    assert view.kept_name == "Test deck"
    assert not view.no_changes


@pytest.mark.usefixtures("tmp_sample_library")
def test_set_split_stages_with_the_mode(
    text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id = _deck(text_export)
    draft = services.update_stage(deck_id, _entry(_fewer_sinks(text_export)))
    seen: list[PdfSplitMode | None] = []

    def stage(_deck_id: int, _parsed: object, mode: PdfSplitMode | None) -> StagedSync:
        seen.append(mode)
        return draft.staged

    monkeypatch.setattr(updating, "_stage", stage)
    services.update_set_split(draft, PdfSplitMode.INFER)
    assert seen == [PdfSplitMode.INFER]
