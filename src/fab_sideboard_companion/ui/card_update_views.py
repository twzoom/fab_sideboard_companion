"""Pure views of a card data update: summary box, toasts and button outcome."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.card_update import NO_COMPARISON, lifecycle_lines
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.ui import markup
from fab_sideboard_companion.ui.models import format_title

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.changes.card_update import (
        CardChanges,
        CardUpdateSummary,
        FlaggedDeck,
    )

SHOWN = 8
"""The lines a list of the summary box shows before "and N more"."""

HEADING = "Card data updated"
NOTHING_ELSE = "Nothing else changed."

_FETCH_PREFIX = "fetch_cards: "
_NOTICE_PREFIX = f"{_FETCH_PREFIX}notice:"
_FETCH_FAILED = 1
_FETCH_NOT_APPLIED = 3


@dataclass(frozen=True, slots=True)
class CappedList:
    """The lines shown and the rest ("and N more"); falsy when there are none."""

    shown: tuple[str, ...] = ()
    rest: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        """Return whether there is any line."""
        return bool(self.shown)

    @property
    def more(self) -> str | None:
        """Return "and N more" for the lines not shown, if any."""
        return f"and {len(self.rest)} more" if self.rest else None


@dataclass(frozen=True, slots=True)
class FlaggedDeckView:
    """A newly flagged deck and what is new on it."""

    deck_id: int
    name: str
    lines: CappedList


@dataclass(frozen=True, slots=True)
class CardUpdateView:
    """The summary box: library text, not yet escaped.

    ``notes`` says why there is no card comparison, or that nothing else
    changed; ``unflagged`` sums up the decks with nothing new in one line.
    """

    heading: str
    caption: str
    new_heroes: CappedList
    changes: CappedList
    flagged: tuple[FlaggedDeckView, ...]
    unflagged: str | None
    notes: tuple[str, ...]
    lifecycle: CappedList = CappedList()
    """Per deck, what was archived or restored (#33)."""


class FetchStatus(StrEnum):
    """How the "Update card data" button's fetch ended."""

    UPDATED = "updated"
    UP_TO_DATE = "up_to_date"
    NOT_APPLIED = "not_applied"
    """Fetched, but the script could not update the decks."""
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class FetchOutcome:
    """The fetch's status, the installed version afterwards and the alert's text."""

    status: FetchStatus
    version: str
    message: str = ""


def _capped(lines: Sequence[str]) -> CappedList:
    return CappedList(tuple(lines[:SHOWN]), tuple(lines[SHOWN:]))


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _caption(summary: CardUpdateSummary) -> str:
    number = summary.deck_count
    decks = f"all {number} decks" if number > 1 else _count(number, "deck")
    parts = [f"{summary.from_version} → {summary.to_version}", f"applied to {decks}"]
    cards = summary.cards
    if cards is not None:
        counts: list[str] = []
        if cards.new_cards:
            counts.append(_count(cards.new_cards, "new card"))
        if cards.gone:
            counts.append(f"{_count(len(cards.gone), 'card')} gone")
        if counts:
            parts.append(", ".join(counts))
    return " · ".join(parts)


def _hero_lines(cards: CardChanges) -> list[str]:
    return [
        f"{hero.key} · {', '.join(format_title(fmt) for fmt in hero.formats)}"
        for hero in cards.new_heroes
    ]


def _change_lines(cards: CardChanges) -> list[str]:
    lines: list[str] = []
    for changes in cards.formats:
        title = format_title(changes.format)
        for what, keys in (
            ("banned", changes.banned),
            ("unbanned", changes.unbanned),
            ("newly legal", changes.legal),
            ("no longer legal", changes.not_legal),
        ):
            lines.extend(f"{title}: {what} {key}" for key in keys)
    lines.extend(f"Living Legend: {key}" for key in cards.living_legends)
    lines.extend(f"Gone from the card data: {key}" for key in cards.gone)
    return lines


def _deck_view(deck: FlaggedDeck) -> FlaggedDeckView:
    lines = [
        f"{'Error' if flag.level is FlagLevel.ERROR else 'Warning'}: {flag.message}"
        for flag in deck.flags
    ]
    if deck.not_ready:
        lines.append(f"No longer Ready: {'; '.join(deck.not_ready)}")
    if deck.reason is not None:
        lines.append(deck.reason[:1].upper() + deck.reason[1:])
    return FlaggedDeckView(deck.deck_id, deck.name, _capped(lines))


def summary_view(summary: CardUpdateSummary) -> CardUpdateView:
    """Return the summary box of a pending card data update."""
    cards = summary.cards
    heroes = [] if cards is None else _hero_lines(cards)
    changes = [] if cards is None else _change_lines(cards)
    unflagged = (
        f"{', '.join(summary.unflagged)}: nothing new." if summary.unflagged else None
    )
    lifecycle = [
        f"{deck.name}: {line}"
        for deck in (*summary.flagged, *summary.unflagged_decks)
        for line in lifecycle_lines(deck.archived, deck.restored)
    ]
    notes: tuple[str, ...] = ()
    if cards is None:
        notes = (NO_COMPARISON,)
    elif not (heroes or changes or summary.flagged or unflagged or lifecycle):
        notes = (NOTHING_ELSE,)
    return CardUpdateView(
        heading=HEADING,
        caption=_caption(summary),
        new_heroes=_capped(heroes),
        changes=_capped(changes),
        flagged=tuple(_deck_view(deck) for deck in summary.flagged),
        unflagged=unflagged,
        notes=notes,
        lifecycle=_capped(lifecycle),
    )


def _change_count(cards: CardChanges) -> int:
    """Return the number of legality changes; cards gone are not counted."""
    return len(cards.living_legends) + sum(
        len(changes.banned)
        + len(changes.unbanned)
        + len(changes.legal)
        + len(changes.not_legal)
        for changes in cards.formats
    )


def _fading_counts(cards: CardChanges | None) -> str:
    if cards is None:
        return "Not compared, no deck newly flagged."
    parts: list[str] = []
    heroes = len(cards.new_heroes)
    if heroes:
        parts.append(f"{heroes} hero{'' if heroes == 1 else 'es'}")
    changes = _change_count(cards)
    if changes:
        parts.append(_count(changes, "change"))
    if not parts:
        return "No deck newly flagged."
    return ", ".join([*parts, "no deck flagged."])


def fading_message(summary: CardUpdateSummary) -> str:
    """Return the fading toast of an update that newly flagged no deck.

    Three lines of Markdown, already escaped. Streamlit cuts a toast after three
    lines, so each has to stay short (owner, #97).
    """
    return "  \n".join(
        (
            f"**{markup.plain(HEADING)}**",
            markup.plain(f"now {summary.to_version}"),
            markup.plain(_fading_counts(summary.cards)),
        )
    )


def updated_message(version: str) -> str:
    """Return the note of an update that left no summary, as escaped Markdown."""
    return markup.plain(f"The card data is now {version}.")


def failure_reason(stderr: str) -> str | None:
    """Return the fetch script's error message, on one line, if it printed one.

    Everything from the last line starting "fetch_cards: " (a notice is not an
    error) to the end: an HTTP error's text spans several lines.
    """
    lines = stderr.splitlines()
    starts = [
        number
        for number, line in enumerate(lines)
        if line.startswith(_FETCH_PREFIX) and not line.startswith(_NOTICE_PREFIX)
    ]
    if not starts:
        return None
    found = " ".join(line.strip() for line in lines[starts[-1] :] if line.strip())
    return found.removeprefix(_FETCH_PREFIX)


def failed(reason: str, *, before: str, after: str) -> FetchOutcome:
    """Return a failed fetch; "unchanged" is said only if the version still is."""
    message = f"The card data could not be updated: {reason.rstrip('.')}."
    if before == after:
        message += " The card data on disk and your decks are unchanged."
    return FetchOutcome(FetchStatus.FAILED, after, message)


def fetch_outcome(
    exit_code: int, stderr: str, *, before: str, after: str
) -> FetchOutcome:
    """Return what the fetch script's exit code and error output mean.

    ``before`` and ``after`` are the installed versions around the run.
    """
    if exit_code == _FETCH_NOT_APPLIED:
        return FetchOutcome(FetchStatus.NOT_APPLIED, after)
    if exit_code == _FETCH_FAILED:
        reason = failure_reason(stderr) or "the fetch script failed (exit code 1)"
        return failed(reason, before=before, after=after)
    if exit_code != 0:
        reason = f"the fetch script ended with exit code {exit_code}"
        return failed(reason, before=before, after=after)
    if before != after:
        return FetchOutcome(FetchStatus.UPDATED, after)
    message = f"The card data is already up to date ({after})."
    return FetchOutcome(FetchStatus.UP_TO_DATE, after, message)
