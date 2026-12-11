"""Services: deck and matchup import."""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import (
    loadout_pick,
    matchup_import,
    matchup_inbox,
    review,
    sync_stage,
    sync_target,
    unsided,
)
from fab_sideboard_companion.changes.sync_stage import ExportFacts
from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.targets import TargetKind, parse_target
from fab_sideboard_companion.importers import ImportFailedError, InputKind
from fab_sideboard_companion.importers import parse_inputs as parse_export_inputs
from fab_sideboard_companion.services import core, import_box
from fab_sideboard_companion.services.core import _cards, _session
from fab_sideboard_companion.services.decks import option_label
from fab_sideboard_companion.services.import_box import too_big
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import (
    Confirmed,
)
from fab_sideboard_companion.store import repo
lazy from fab_sideboard_companion.domain.decklist import DeckList

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.loadout_pick import DefaultPick
    from fab_sideboard_companion.changes.sync_stage import StagedChange, StagedSync
    from fab_sideboard_companion.changes.sync_target import (
        DeckChoice,
        SyncTarget,
    )
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.enums import (
        Format,
        PdfSplitMode,
    )
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.services.import_box import ImportItem
    from fab_sideboard_companion.services.views.models import (
        DroppedFile,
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

    A dropped PDF's file name gives the deck name (``pdf_deck_name``).

    Raises:
        ImportFailedError: with ``reason`` and ``problems``.

    """
    pdf_file_name = next(
        (item.name for item in items if item.kind is InputKind.PDF), None
    )
    return parse_export_inputs(
        _cards(), *(item.data for item in items), pdf_file_name=pdf_file_name
    )


def parsed_summary(parsed: ParsedExports) -> ParsedSummary:
    """Return what the exports say (sources, name, hero, format, link)."""
    return deck_views.parsed_summary(parsed, _cards())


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
    parsed: ParsedExports | None = None,
) -> Confirmed:
    """Save the staged sync (``submit_sync``, then commit).

    ``parsed`` are the exports whose PDF matchups import with it: held while
    the sync is a pending review or a loadout pick is open, imported at once
    otherwise (``matchup_inbox``); the result is ``Confirmed.matchups``.

    A sync that changes no matchup (and a new deck) is written at once; any
    other is stored as a pending review (``Confirmed.pending``) and nothing of
    the deck changes until it is applied.
    ``decklist`` is the split editor's correction (``None``: unchanged);
    ``loadout_choice`` the picker's answer and ``modular_zones`` the modular
    slots (``None``: keep the saved ones).

    Raises:
        StaleSyncError: the deck or the store moved since the stage.
        ReviewPendingError: the deck already has a pending review.
        SyncError: a bad correction or a missing loadout choice.

    An import (``parsed`` given) with no ``loadout_choice`` whose main
    equipment overflows the slots picks the default loadout itself
    (``loadout_pick``; owner decision): its warning goes into the sync's
    warnings and ``Confirmed.loadout_warning``. ``Confirmed.unsided`` is the
    import's ``UnsidedReport`` as the confirmed split leaves it; nothing moves.
    """
    pick = None
    if parsed is not None and loadout_choice is None:
        pick = _loadout_pick(staged, decklist, modular_zones, parsed)
    if pick is not None:
        loadout_choice = pick.choice
        staged = _with_warning(staged, pick.warning)
    warning = None if pick is None else pick.warning
    export = staged.export or ExportFacts()
    final = staged.decklist if decklist is None else decklist
    report = unsided.current_report(export.unsided, final)
    with _session() as session:
        outcome = review.submit_sync(
            session,
            _cards(),
            staged,
            review.Answers(decklist, loadout_choice, modular_zones),
            today=core.today(),
        )
        deck_id = (
            outcome.deck_id
            if isinstance(outcome, review.Pending)
            else outcome.result.deck_id
        )
        deck = repo.get_deck(session, deck_id)
        if parsed is not None and matchup_inbox.wants_import(staged):
            try:
                found = matchup_import.pdf_matchups(_cards(), parsed, deck.format)
            except matchup_import.MatchupImportError:
                found = ()  # the sync is saved; the PDF's matchups are not
            matchup_inbox.hold(session, deck, found)
        auto = matchup_inbox.release_held(session, _cards(), deck)
        name = deck.name
        session.commit()
    if isinstance(outcome, review.Pending):
        return Confirmed(
            deck_id,
            name,
            is_new=False,
            version_added=False,
            pending=True,
            matchups=auto,
            loadout_warning=warning,
            unsided=report,
        )
    return Confirmed(
        deck_id,
        name,
        staged.is_new,
        outcome.result.version_added,
        matchups=auto,
        loadout_warning=warning,
        unsided=report,
    )


def _loadout_pick(
    staged: StagedChange,
    decklist: DeckList | None,
    zones: ModularZones | None,
    parsed: ParsedExports,
) -> DefaultPick | None:
    """Return the default loadout the import picks (``loadout_pick``), if any."""
    final = staged.decklist if decklist is None else decklist
    try:
        found = matchup_import.pdf_matchups(_cards(), parsed, staged.format)
    except matchup_import.MatchupImportError:
        found = ()
    return loadout_pick.pick_default(
        final,
        found,
        _cards(),
        staged.kept_choice,
        staged.kept_zones if zones is None else zones,
    )


def _with_warning(staged: StagedChange, warning: str) -> StagedChange:
    """Return ``staged`` with ``warning`` among its export's warnings."""
    export = staged.export or ExportFacts()
    export = replace(export, warnings=(*export.warnings, warning))
    return replace(staged, export=export)


# --- Fabrary matchup entries -------------------------------------------------------------


def deck_name(deck_id: int) -> str:
    """Return the deck's own name.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).name


def deck_format(deck_id: int) -> Format:
    """Return the deck's format.

    Raises:
        DeckNotFoundError: no such deck.

    """
    with _session() as session:
        return repo.get_deck(session, deck_id).format


# --- Import of a new deck (the new app) -----------------------------------------------


class MatchupState(StrEnum):
    """What happened to the export's matchups."""

    NONE_IN_EXPORT = "none_in_export"
    """No decklist registration pdf, or one without matchups."""
    WAITING = "waiting"
    """They import later (a loadout pick or a card data update is needed first)."""
    IMPORTED = "imported"


@dataclass(frozen=True)
class NewDeckImport:
    """What importing a new deck did, for the page it opens on."""

    deck_id: int
    deck_name: str
    matchups: MatchupState
    matchups_created: int
    unclear_names: int
    """Created matchups that name no hero yet (their Fabrary name stands for it)."""
    unsided_cards: int
    unsided_copies: int | None
    """Copies main holds beyond the size all matchups agree on, if known."""
    warnings: tuple[str, ...]


def import_new_deck(
    payload: Sequence[object], fmt: Format | None = None
) -> NewDeckImport:
    """Import the box's entries as a new deck, at once (``fill``, then the sync).

    The deck is new whatever saved deck has the same link or hero (owner
    decision); updating one is a later step.

    Raises:
        ImportFailedError: an entry was refused, or the exports can't be read.
        FormatNeededError: the format is open and ``fmt`` is not given.
        SyncError: ``fmt`` is not one of the formats to choose.

    """
    box = import_box.fill(payload)
    if box.problems:
        raise ImportFailedError(" ".join(box.problems), box.problems)
    if not box.items:
        msg = "Drop or paste a Fabrary export first."
        raise ImportFailedError(msg)
    parsed = parse_items(box.items)
    staged = stage_sync(parsed, NEW_DECK, fmt=fmt)
    done = confirm_sync(staged, parsed=parsed)
    export = staged.export or ExportFacts()
    warnings = (
        export.warnings
        if done.loadout_warning is None or done.loadout_warning in export.warnings
        else (*export.warnings, done.loadout_warning)
    )
    if done.matchups is not None:
        state = MatchupState.IMPORTED
        created = done.matchups.created
    else:
        waiting = export.pdf_has_matchups
        state = MatchupState.WAITING if waiting else MatchupState.NONE_IN_EXPORT
        created = ()
    report = done.unsided
    return NewDeckImport(
        done.deck_id,
        done.deck_name,
        state,
        len(created),
        sum(1 for key in created if _is_name_target(key.hero)),
        0 if report is None else len(report.cards),
        None if report is None else report.surplus,
        warnings,
    )


def _is_name_target(hero: CardKey) -> bool:
    target = parse_target(hero.name)
    return target is not None and target.kind is TargetKind.NAME


def box_state(payload: Sequence[object]) -> import_box.BoxState:
    """Return what the box holds after these entries (``import_box.fill``)."""
    return import_box.fill(payload)
