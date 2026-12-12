"""Pure view of a staged update (a sync into the open deck): what the review shows.

No Streamlit and no store: ``build`` turns a ``StagedSync`` into plain strings
(pitch words, no markup) the dialog draws.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.services.views import deck_views
from fab_sideboard_companion.services.views.models import format_title

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.diff import DecklistDiff
    from fab_sideboard_companion.changes.sync_stage import StagedSync
    from fab_sideboard_companion.domain.decklist import DeckList

SPLIT_TITLES = {
    PdfSplitMode.KEEP: "Keep my saved split",
    PdfSplitMode.INFER: "Use Fabrary's split",
}
"""The review's split choice, as the sync review words it."""


@dataclass(frozen=True)
class ChangeGroup:
    """One kind of decklist change with its lines."""

    title: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class SplitChoice:
    """One split the review offers: what it changes against the approved decklist."""

    mode: PdfSplitMode
    title: str
    caption: str
    chosen: bool


@dataclass(frozen=True)
class UpdateView:
    """Everything the update review shows."""

    sources: str
    hero: str
    format: str
    no_changes: bool
    changes: tuple[str, ...]
    kept_name: str | None
    """The deck keeps this name while its Fabrary name changes."""
    link_warning: str | None
    splits: tuple[SplitChoice, ...]
    """Both splits, only when they give different decklists."""
    differences: tuple[str, ...]
    groups: tuple[ChangeGroup, ...]
    notes: tuple[str, ...]
    log: tuple[str, ...]
    split_kept_note: str | None
    """Said when the PDF has no matchups, so the saved split is kept."""


def change_groups(changes: DecklistDiff) -> tuple[ChangeGroup, ...]:
    """Slice ``human_summary()`` into its groups (empty groups dropped)."""
    summary = changes.human_summary()
    sizes = (
        ("Added", len(changes.added)),
        ("Cut", len(changes.cut)),
        ("Moved", len(changes.moves)),
        ("Count changes", len(changes.count_changed)),
        ("Other zone changes", len(changes.rezoned)),
    )
    groups: list[ChangeGroup] = []
    start = 0
    for title, size in sizes:
        if size:
            groups.append(ChangeGroup(title, tuple(summary[start : start + size])))
        start += size
    return tuple(groups)


def _sources(staged: StagedSync, *, has_text: bool) -> str:
    if has_text and staged.split_mode is not None:
        return "Card list txt and decklist registration pdf"
    return "Card list txt only" if has_text else "Decklist registration pdf only"


def _splits(
    staged: StagedSync, previous: DeckList, option_decklist: DeckList | None
) -> tuple[SplitChoice, ...]:
    other = staged.other_split
    mode = staged.split_mode
    if other is None or mode is None or option_decklist is None:
        return ()
    decklists = {mode: staged.decklist, other.mode: option_decklist}
    return tuple(
        SplitChoice(
            m,
            SPLIT_TITLES[m],
            deck_views.option_caption(diff(previous, decklists[m])),
            chosen=m is mode,
        )
        for m in SPLIT_TITLES
    )


def build(
    staged: StagedSync,
    previous: DeckList,
    log: tuple[str, ...],
    *,
    has_text: bool,
) -> UpdateView:
    """Return the review's data for ``staged`` of an existing deck.

    ``previous`` is the last approved decklist; ``log`` the export's own lines.
    """
    other = staged.other_split
    splits = _splits(staged, previous, None if other is None else other.decklist)
    differences: tuple[str, ...] = ()
    if other is not None and staged.split_mode is not None:
        by_mode = {staged.split_mode: staged.decklist, other.mode: other.decklist}
        differences = deck_views.split_differences(
            by_mode[PdfSplitMode.KEEP], by_mode[PdfSplitMode.INFER]
        )
    kept_name = None
    if staged.fabrary_name_change is not None and staged.before is not None:
        kept_name = staged.before.name
    notes = (
        *(f"Split: {note.message}" for note in staged.export.split_notes),
        *(f"Import: {warning}" for warning in staged.export.warnings),
    )
    mode = staged.split_mode
    kept_note = None
    if other is None and mode is not None and not staged.export.pdf_has_matchups:
        kept_note = "The PDF has no matchups, so your saved split is kept."
    return UpdateView(
        sources=_sources(staged, has_text=has_text),
        hero=str(staged.decklist.hero),
        format=format_title(staged.format),
        no_changes=staged.is_empty and other is None,
        changes=staged.deck_changes(),
        kept_name=kept_name,
        link_warning=staged.link_warning,
        splits=splits,
        differences=differences,
        groups=change_groups(diff(previous, staged.decklist)),
        notes=notes,
        log=log,
        split_kept_note=kept_note,
    )
