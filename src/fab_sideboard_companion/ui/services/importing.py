"""Services: deck and matchup import."""

from dataclasses import replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import (
    matchup_import,
    review,
    sync_stage,
    sync_target,
)
from fab_sideboard_companion.importers import ImportFailedError
from fab_sideboard_companion.importers import parse_inputs as parse_export_inputs
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.ui import (
    views,
)
from fab_sideboard_companion.ui.import_box import too_big
from fab_sideboard_companion.ui.models import (
    Confirmed,
)
from fab_sideboard_companion.ui.services import core
from fab_sideboard_companion.ui.services.core import _cards, _session
from fab_sideboard_companion.ui.services.decks import option_label
lazy from fab_sideboard_companion.domain.cards import CardKey
lazy from fab_sideboard_companion.domain.decklist import DeckList

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fab_sideboard_companion.changes.matchup_import import (
        HeroAnswer,
        MatchupImportResult,
        StagedMatchupImport,
    )
    from fab_sideboard_companion.changes.sync_stage import StagedChange, StagedSync
    from fab_sideboard_companion.changes.sync_target import (
        DeckChoice,
        SyncTarget,
    )
    from fab_sideboard_companion.domain.enums import (
        Format,
        PdfSplitMode,
    )
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.ui.import_box import ImportItem
    from fab_sideboard_companion.ui.models import (
        DroppedFile,
        MatchupImportView,
        ParsedSummary,
    )


# --- Import -------------------------------------------------------------------


def parse_inputs(text: str | None, dropped: DroppedFile | None) -> ParsedExports:
    """Read the pasted text and/or the dropped file (``parse_inputs``).

    Inputs are told apart by content (a PDF starts with ``%PDF-``), so a
    dropped ``.txt`` is the card list txt. A file over 2 MB is refused unread.

    Raises:
        ImportFailedError: with ``reason`` and ``problems``.

    """
    inputs: list[str | bytes] = [] if text is None else [text]
    if dropped is not None:
        message = too_big(dropped)
        if message is not None:
            raise ImportFailedError(message)
        inputs.append(dropped.data)
    return parse_export_inputs(_cards(), *inputs)


def parse_items(items: Sequence[ImportItem]) -> ParsedExports:
    """Read what the Import Deck page's box holds (``parse_inputs``).

    Raises:
        ImportFailedError: with ``reason`` and ``problems``.

    """
    return parse_export_inputs(_cards(), *(item.data for item in items))


def parsed_summary(parsed: ParsedExports) -> ParsedSummary:
    """Return what the exports say (sources, name, hero, format, link)."""
    return views.parsed_summary(parsed, _cards())


def pick_target(
    parsed: ParsedExports, open_deck_id: int | None
) -> SyncTarget | DeckChoice:
    """Return where the export goes, or the user's choice (``pick_target``)."""
    with _session() as session:
        return sync_target.pick_target(session, parsed, open_deck_id)


def copy_sources(parsed: ParsedExports) -> tuple[tuple[int, str], ...]:
    """Return ``(deck id, label)`` of the decks a new deck can copy its plan from."""
    with _session() as session:
        options = sync_target.copy_sources(session, parsed)
    return tuple(
        (option.target.deck_id, option_label(option))
        for option in options
        if option.target.deck_id is not None
    )


def stage_sync(
    parsed: ParsedExports,
    target: SyncTarget,
    split_mode: PdfSplitMode | None = None,
    *,
    fmt: Format | None = None,
    copy_from: int | None = None,
) -> StagedSync:
    """Stage the sync for the review; nothing is saved (``stage_sync``).

    ``split_mode`` is the review's PDF split mode choice (saved on confirm);
    ``fmt`` is the user's pick where a new deck's format is open; ``copy_from``
    the saved deck a new deck copies its plan from.

    Raises:
        ImportFailedError: building the deck failed.
        StaleSyncError: the target deck no longer exists.
        FormatNeededError: a new deck's format is open and ``fmt`` is not given.
        SyncError: another hero, or the last version no longer fits the card data.

    """
    with _session() as session:
        return sync_stage.stage_sync(
            session,
            _cards(),
            parsed,
            target,
            split_mode=split_mode,
            fmt=fmt,
            copy_from=copy_from,
        )


def confirm_sync(
    staged: StagedChange,
    decklist: DeckList | None = None,
    loadout_choice: LoadoutChoice | None = None,
    modular_zones: ModularZones | None = None,
) -> Confirmed:
    """Save the staged sync (``submit_sync``, then commit).

    A sync that changes no matchup (and a new deck) is written at once; any
    other is stored as a pending review (``Confirmed.pending``) and nothing of
    the deck changes until it is applied (#30).
    ``decklist`` is the split editor's correction (``None``: unchanged);
    ``loadout_choice`` the picker's answer and ``modular_zones`` the modular
    slots (``None``: keep the saved ones).

    Raises:
        StaleSyncError: the deck or the store moved since the stage.
        ReviewPendingError: the deck already has a pending review.
        SyncError: a bad correction or a missing loadout choice.

    """
    with _session() as session:
        outcome = review.submit_sync(
            session,
            _cards(),
            staged,
            review.Answers(decklist, loadout_choice, modular_zones),
            today=core.today(),
        )
        if isinstance(outcome, review.Pending):
            name = repo.get_deck(session, outcome.deck_id).name
            session.commit()
            return Confirmed(
                outcome.deck_id, name, is_new=False, version_added=False, pending=True
            )
        result = outcome.result
        name = repo.get_deck(session, result.deck_id).name
        session.commit()
    return Confirmed(result.deck_id, name, staged.is_new, result.version_added)


# --- Matchup import (#18) -------------------------------------------------------


def deck_name(deck_id: int) -> str:
    """Return the deck's own name.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).name


def stage_matchup_import(deck_id: int, parsed: ParsedExports) -> StagedMatchupImport:
    """Stage importing the PDF's matchups into the deck (``stage_matchup_import``).

    Raises:
        MatchupImportError: no PDF, another hero, a line that can't be used,
            a missing deck.
        LoadoutChoiceNeededError: the deck's default loadout needs a choice.

    """
    with _session() as session:
        return matchup_import.stage_matchup_import(session, _cards(), deck_id, parsed)


def confirm_matchup_import(
    staged: StagedMatchupImport,
    hero_answers: Mapping[int, HeroAnswer],
    loadout_answers: Mapping[int, LoadoutChoice],
) -> MatchupImportResult:
    """Write the staged matchups and rules (``confirm_matchup_import``, then commit).

    Raises:
        StaleMatchupImportError: the deck or the card data moved since the stage.
        MatchupImportError: an answer the service refuses.

    """
    with _session() as session:
        result = matchup_import.confirm_matchup_import(
            session,
            _cards(),
            staged,
            hero_answers=hero_answers,
            loadout_answers=loadout_answers,
        )
        session.commit()
    return result


def matchup_import_view(
    staged: StagedMatchupImport,
    hero_picks: Mapping[int, HeroAnswer],
    loadout_picks: Mapping[int, Mapping[str, CardKey]],
) -> MatchupImportView:
    """Return the import screen's state (``views.matchup_import_view``).

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _session() as session:
        deck = repo.get_deck(session, staged.deck_id)
        hero = deck.hero_key
        tags = plans.load_tags(session, deck)
    view = views.matchup_import_view(staged, hero_picks, loadout_picks, _cards(), hero)
    return replace(view, ready=views.ready_rows(staged, tags))


def deck_format(deck_id: int) -> Format:
    """Return the deck's format.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).format
