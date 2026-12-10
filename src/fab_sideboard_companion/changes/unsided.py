"""Main deck cards no Fabrary matchup mentions: read the report, move copies.

The decklist registration pdf doesn't mark the sideboard, so a card no matchup
sides in is inferred as main (``importers.fabrary.deck.UnsidedReport``). Nothing
moves by itself: ``move_to_sideboard`` moves the copies the user picks, saved
like the deck page's split editor (spec "Deck import & sync").
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes import deck_edit, review
from fab_sideboard_companion.changes.sync_stage import SyncError
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Mapping

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey


class MoveRefusedError(SyncError):
    """A move names no copies, or copies the main deck can't give; nothing is written."""


def current_report(
    report: UnsidedReport | None, decklist: DeckList
) -> UnsidedReport | None:
    """Return what is left of ``report`` with ``decklist`` (the deck as it is now).

    Each card keeps at most its copies in main, a card gone from main is
    dropped, and ``surplus`` is what main now holds beyond ``default_size``
    (never below 0), whichever cards moved. ``None`` once nothing is left to say.
    """
    if report is None:
        return None
    main = decklist.main
    cards = tuple(
        (key, left)
        for key, copies in report.cards
        if (left := min(copies, main[key])) > 0
    )
    default = report.default_size
    surplus = None if default is None else max(0, decklist.match_deck_count - default)
    if not cards and not surplus:
        return None
    return UnsidedReport(surplus, default, cards)


def _refusals(moves: Mapping[CardKey, int], main: Counter[CardKey]) -> list[str]:
    """Return why ``moves`` can't be made; main holds deck cards only, all sideboardable."""
    if not moves:
        return ["no copies to move"]
    problems = []
    for key, count in sorted(moves.items()):
        if count < 1:
            problems.append(f"{key}: move at least 1 copy, not {count}")
        elif not main[key]:
            problems.append(f"{key}: not a card of the main deck")
        elif count > main[key]:
            problems.append(f"{key}: {count} copies, but main has {main[key]}")
    return problems


def move_to_sideboard(
    session: Session,
    database: CardDatabase,
    deck_id: int,
    moves: Mapping[CardKey, int],
    *,
    today: dt.date,
) -> review.Applied | review.Pending:
    """Move ``moves`` copies per card from main to the sideboard, like the split editor.

    The edit is staged from the stored deck (``deck_edit.stage_edit``) and
    submitted with ``review.submit_sync``: saved at once, or stored as a pending
    review when it changes a matchup. Flush, never commit. Trap: like the split
    editor, it sets the PDF split mode to ``KEEP`` (``deck_edit.edited``), so a
    later PDF neither infers the split nor gives an ``UnsidedReport``. The
    caller then runs ``matchup_inbox.release_held``, as the split editor's save
    does.

    Raises:
        MoveRefusedError: no moves, a count below 1, more copies than main has,
            or a card not in main; checked before any write.
        ReviewPendingError: the deck already has a pending review.
        SyncError: see ``deck_edit.stage_edit`` and ``review.submit_sync``.

    """
    staged = deck_edit.stage_edit(session, database, deck_id)
    before = staged.decklist
    main = before.main
    problems = _refusals(moves, main)
    if problems:
        raise MoveRefusedError("; ".join(problems))
    moved = Counter(moves)
    final = DeckList(
        before.hero,
        database,
        main=main - moved,
        default_loadout=before.default_loadout,
        side_cards=before.side_cards + moved,
        side_equipment=before.side_equipment,
        demi_heroes=before.demi_heroes,
    )
    return review.submit_sync(
        session,
        database,
        deck_edit.edited(staged, final),
        review.Answers(decklist=final),
        today=today,
    )
