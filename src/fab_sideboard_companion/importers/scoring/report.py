"""The Markdown report of a generator's scores.

It names decks by their number in the set and never holds an author key. The same
scores always give the same text: no dates, every list in a fixed order.
"""

from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from fab_sideboard_companion.importers.scoring.parts import SPLIT_SEED, Part
from fab_sideboard_companion.importers.scoring.score import Sides

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers.scoring.score import (
        MatchupScore,
        MissedSwap,
        SetScore,
        Tally,
    )


def _percent(share: float | None) -> str:
    return "-" if share is None else f"{share:.1%}"


def _rates(tally: Tally) -> tuple[str, str]:
    return _percent(tally.precision), _percent(tally.recall)


def _table(
    title: str, header: Sequence[str], rows: Iterable[Sequence[object]]
) -> Iterator[str]:
    """Yield a section with a table, or with "None." without rows."""
    yield from ("", f"## {title}", "")
    lines = [f"| {' | '.join(str(cell) for cell in row)} |" for row in rows]
    if not lines:
        yield "None."
        return
    yield f"| {' | '.join(header)} |"
    yield f"|{'---|' * len(header)}"
    yield from lines


def _overall(score: SetScore) -> Iterator[str]:
    kinds = [("Cards", score.cards)]
    if score.has_roles:
        kinds.append(("Roles", score.roles))
    rows = [
        (f"{what} {way}", *_rates(tally), tally.right, tally.suggested, tally.real)
        for what, sides in kinds
        for way, tally in (("in", sides.cards_in), ("out", sides.cards_out))
    ]
    yield from _table(
        "Overall", ("", "Precision", "Recall", "Right", "Suggested", "Real"), rows
    )
    if not score.has_roles:
        yield from ("", "No role scores: the card data gives no role tags yet.")


def _families(score: SetScore) -> Iterator[str]:
    rows = [
        (
            family,
            *_rates(sides.cards_in),
            sides.cards_in.suggested,
            *_rates(sides.cards_out),
            sides.cards_out.suggested,
        )
        for family, sides in score.families.items()
    ]
    header = ("Family", "In precision", "In recall", "In suggested")
    header += ("Out precision", "Out recall", "Out suggested")
    yield from _table("Rule families", header, rows)


def _missed(
    title: str,
    swaps: Iterable[MissedSwap],
    group: Callable[[MissedSwap], CardKey],
    other: Callable[[MissedSwap], CardKey],
    header: Sequence[str],
) -> Iterator[str]:
    """Yield the swaps no family explains, the group with the most copies first."""
    groups: defaultdict[CardKey, list[MissedSwap]] = defaultdict(list)
    for swap in swaps:
        groups[group(swap)].append(swap)

    def copies(found: Iterable[MissedSwap], *, goes_in: bool) -> int:
        return sum(swap.count for swap in found if swap.goes_in is goes_in)

    def others(found: Iterable[MissedSwap], *, goes_in: bool) -> str:
        counts: Counter[CardKey] = Counter()
        for swap in found:
            if swap.goes_in is goes_in:
                counts[other(swap)] += swap.count
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return "; ".join(f"{count} {key}" for key, count in ranked) or "-"

    ranked = sorted(
        groups.items(), key=lambda item: (-sum(s.count for s in item[1]), item[0])
    )
    rows = [
        (
            key,
            copies(found, goes_in=True),
            others(found, goes_in=True),
            copies(found, goes_in=False),
            others(found, goes_in=False),
        )
        for key, found in ranked
    ]
    yield from _table(title, header, rows)


def _similar(matchups: Sequence[MatchupScore]) -> str:
    counts = [m.similar_decks for m in matchups if m.similar_decks is not None]
    return f"{sum(counts) / len(counts):.1f}" if counts else "-"


def _heroes(score: SetScore) -> Iterator[str]:
    heroes: defaultdict[CardKey, list[MatchupScore]] = defaultdict(list)
    for matchup in score.matchups:
        heroes[matchup.hero].append(matchup)
    rows = []
    for hero, matchups in sorted(heroes.items()):
        sides = sum((matchup.cards for matchup in matchups), Sides())
        rows.append(
            (
                hero,
                len({matchup.file for matchup in matchups}),
                len(matchups),
                *_rates(sides.cards_in),
                *_rates(sides.cards_out),
                _similar(matchups),
                sum(matchup.similar_decks == 0 for matchup in matchups),
            )
        )
    header = ("Hero", "Decks", "Matchups", "In precision", "In recall")
    header += ("Out precision", "Out recall", "Similar decks (average)")
    yield from _table("Heroes", (*header, "Matchups without similar decks"), rows)


def _matchups(score: SetScore) -> Iterator[str]:
    header = ["Deck", "Hero", "Opponent", "Turn order", "In precision", "In recall"]
    header += ["Out precision", "Out recall"]
    if score.has_roles:
        header += ["Role in precision", "Role in recall"]
        header += ["Role out precision", "Role out recall"]
    rows = []
    for matchup in score.matchups:
        sides = [matchup.cards, matchup.roles] if score.has_roles else [matchup.cards]
        rates = [
            rate
            for side in sides
            for rate in (*_rates(side.cards_in), *_rates(side.cards_out))
        ]
        similar = "-" if matchup.similar_decks is None else matchup.similar_decks
        order = "-" if matchup.turn_order is None else matchup.turn_order.value
        number = matchup.file.removeprefix("deck-").removesuffix(".json")
        rows.append((number, matchup.hero, matchup.opponent, order, *rates, similar))
    yield from _table("Matchups", (*header, "Similar decks"), rows)


def build_report(generator: str, score: SetScore, *, card_data: str) -> str:
    """Return the report of one generator on one part of the set."""
    lines = [
        f"# Sideboard plan scores: {generator}",
        "",
        f"- Part of the set: {score.part.value} (seed {SPLIT_SEED})",
        f"- Card data: {card_data}",
        f"- Scored: {score.decks} decks, {len(score.matchups)} matchups",
    ]
    if score.left_out:
        kinds = ", ".join(f"{n} {kind}" for kind, n in sorted(score.left_out.items()))
        total = sum(score.left_out.values())
        lines.append(f"- Left out, their split isn't exact: {total} decks ({kinds})")
    if score.all_splits:
        lines.append("- Decks whose split isn't exact are scored too")
    if score.part is Part.HELD_BACK:
        lines.append("- For final scores only: never tune on this part")
    swaps = [swap for matchup in score.matchups for swap in matchup.missed]
    lines += _overall(score)
    lines += _families(score)
    lines += _heroes(score)
    lines += _missed(
        "Unexplained swaps by card",
        swaps,
        lambda swap: swap.card,
        lambda swap: swap.opponent,
        ("Card", "Copies in", "In against", "Copies out", "Out against"),
    )
    lines += _missed(
        "Unexplained swaps by opponent",
        swaps,
        lambda swap: swap.opponent,
        lambda swap: swap.card,
        ("Opponent", "Copies in", "Cards in", "Copies out", "Cards out"),
    )
    lines += _matchups(score)
    return "\n".join((*lines, ""))
