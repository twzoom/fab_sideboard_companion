"""Main deck cards no Fabrary matchup mentions: what is left of the report.

The decklist registration pdf doesn't mark the sideboard, so a card no matchup
sides in is inferred as main (``importers.fabrary.deck.UnsidedReport``).
"""

from fab_sideboard_companion.importers.fabrary.deck import UnsidedReport
lazy from fab_sideboard_companion.domain.decklist import DeckList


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
