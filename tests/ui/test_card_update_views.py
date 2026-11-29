"""Tests for the card data update's pure views."""

from fab_sideboard_companion.changes.card_update import (
    NO_COMPARISON,
    CardChanges,
    CardUpdateSummary,
    FlaggedDeck,
    FormatChanges,
    MovedDeck,
    NewFlag,
    NewHero,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel, Format, Pitch
from fab_sideboard_companion.ui import card_update_views
from fab_sideboard_companion.ui.card_update_views import CappedList

SINK = CardKey("Sink Below", Pitch.RED)


def summary(
    cards: CardChanges | None,
    *,
    moved: tuple[int, ...] = (1, 2, 3),
    flagged: tuple[FlaggedDeck, ...] = (),
    unflagged: tuple[MovedDeck, ...] = (),
) -> CardUpdateSummary:
    return CardUpdateSummary(
        from_version="v1",
        to_version="v2",
        cards=cards,
        moved=moved,
        flagged=flagged,
        unflagged_decks=unflagged,
    )


def test_view_sections() -> None:
    cards = CardChanges(
        new_heroes=(NewHero(key=CardKey("Kano"), formats=(Format.CC, Format.SAGE)),),
        formats=(
            FormatChanges(format=Format.CC, banned=(SINK,)),
            FormatChanges(format=Format.SAGE, not_legal=(SINK,)),
        ),
        living_legends=(CardKey("Bravo, Showstopper"),),
        new_cards=214,
        gone=(CardKey("Old Card", Pitch.YELLOW),),
    )
    flagged = FlaggedDeck(
        deck_id=1,
        name="Dash",
        flags=(
            NewFlag(level=FlagLevel.ERROR, message="Sink Below (red) is banned."),
            NewFlag(level=FlagLevel.WARNING, message="Something."),
        ),
        not_ready=("Kano", "Briar"),
        reason="needs a default loadout choice",
    )
    view = card_update_views.summary_view(
        summary(
            cards,
            flagged=(flagged,),
            unflagged=(MovedDeck(deck_id=2, name="Kano Silver"),),
        )
    )
    assert view.heading == "Card data updated"
    assert view.caption == (
        "v1 → v2 · applied to all 3 decks · 214 new cards, 1 card gone"
    )
    assert view.new_heroes.shown == ("Kano · Classic Constructed, Silver Age",)
    assert view.changes.shown == (
        "Classic Constructed: banned Sink Below (red)",
        "Silver Age: no longer legal Sink Below (red)",
        "Living Legend: Bravo, Showstopper",
        "Gone from the card data: Old Card (yellow)",
    )
    (deck,) = view.flagged
    assert (deck.deck_id, deck.name) == (1, "Dash")
    assert deck.lines.shown == (
        "Error: Sink Below (red) is banned.",
        "Warning: Something.",
        "No longer Ready: Kano; Briar",
        "Needs a default loadout choice",
    )
    assert view.unflagged == "Kano Silver: nothing new."
    assert view.notes == ()


def test_long_lists_are_capped() -> None:
    gone = tuple(CardKey(f"Card {number:02}") for number in range(11))
    flags = tuple(
        NewFlag(level=FlagLevel.ERROR, message=f"Error {number}") for number in range(9)
    )
    view = card_update_views.summary_view(
        summary(
            CardChanges(gone=gone),
            flagged=(FlaggedDeck(deck_id=1, name="Dash", flags=flags),),
        )
    )
    assert len(view.changes.shown) == card_update_views.SHOWN == 8
    assert len(view.changes.rest) == 3
    assert view.changes.more == "and 3 more"
    assert view.flagged[0].lines.more == "and 1 more"
    assert CappedList(("a",)).more is None
    assert not view.new_heroes


def test_empty_summary() -> None:
    view = card_update_views.summary_view(summary(CardChanges(), moved=(1,)))
    assert view.caption == "v1 → v2 · applied to 1 deck"
    assert not view.new_heroes
    assert not view.changes
    assert (view.flagged, view.unflagged) == ((), None)
    assert view.notes == ("Nothing else changed.",)
    uncompared = card_update_views.summary_view(summary(None, moved=()))
    assert uncompared.caption == "v1 → v2 · applied to 0 decks"
    assert uncompared.notes == (NO_COMPARISON,)


def fading(cards: CardChanges | None, version: str = "v2") -> list[str]:
    """Return the lines of the fading toast of an update to ``version``."""
    found = summary(cards).model_copy(update={"to_version": version})
    return card_update_views.fading_message(found).split("  \n")


def heroes(number: int) -> tuple[NewHero, ...]:
    return tuple(
        NewHero(key=CardKey(f"Hero {n}"), formats=(Format.CC,)) for n in range(number)
    )


def test_fading_message_is_three_lines() -> None:
    cards = CardChanges(
        new_heroes=heroes(2),
        formats=(
            FormatChanges(
                format=Format.CC, banned=(SINK,), unbanned=(SINK,), legal=(SINK,)
            ),
            FormatChanges(format=Format.SAGE, not_legal=(SINK,)),
        ),
        living_legends=(CardKey("Bravo, Showstopper"),),
        gone=(CardKey("Old Card", Pitch.YELLOW),),
    )
    found = summary(cards).model_copy(
        update={"to_version": "vault-2026-11-29-ab12cd34"}
    )
    assert card_update_views.fading_message(found) == (
        "**Card data updated**  \n"
        "now vault-2026-11-29-ab12cd34  \n"
        "2 heroes, 5 changes, no deck flagged."
    )


def test_fading_message_counts_changes() -> None:
    one = (FormatChanges(format=Format.CC, banned=(SINK,)),)
    two = (FormatChanges(format=Format.CC, banned=(SINK,), legal=(SINK,)),)
    assert fading(CardChanges(new_heroes=heroes(1), formats=one))[2] == (
        "1 hero, 1 change, no deck flagged."
    )
    assert fading(CardChanges(formats=two))[2] == "2 changes, no deck flagged."
    assert fading(CardChanges(new_heroes=heroes(1)))[2] == "1 hero, no deck flagged."
    assert fading(CardChanges(formats=one))[2] == "1 change, no deck flagged."
    nothing = CardChanges(new_cards=3, gone=(SINK,))
    assert fading(nothing)[2] == "No deck newly flagged."


def test_fading_message_escapes_markdown() -> None:
    lines = fading(CardChanges(), version="v_2<*>")
    assert lines[1] == "now v\\_2&lt;\\*&gt;"
    assert card_update_views.updated_message("v_2") == "The card data is now v\\_2."


def test_fading_message_without_comparison() -> None:
    assert fading(None) == [
        "**Card data updated**",
        "now v2",
        "Not compared, no deck newly flagged.",
    ]


def test_failure_reason_skips_notices() -> None:
    stderr = "fetch_cards: notice: some products\n"
    assert card_update_views.failure_reason(stderr) is None
    stderr += "fetch_cards: first\nfetch_cards: last\n"
    assert card_update_views.failure_reason(stderr) == "last"


def test_failed_says_unchanged_only_for_the_same_version() -> None:
    same = card_update_views.failed("no network.", before="v1", after="v1")
    assert same.message == (
        "The card data could not be updated: no network. The card data on disk and "
        "your decks are unchanged."
    )
    moved = card_update_views.failed("it stopped", before="v1", after="v2")
    assert moved.message == "The card data could not be updated: it stopped."
