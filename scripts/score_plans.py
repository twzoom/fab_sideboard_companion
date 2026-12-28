"""Score generators of sideboard plans on the private scoring set.

    uv run python scripts/score_plans.py [--generator similar] [--held-back]

It runs every baseline (or the named generators) over the decks of the scoring set
(docs/README.md "Scoring set") and compares each matchup with the player's real plan.
Each generator gets a Markdown report in the set's folder, ``report-<generator>``;
the terminal shows the overall scores. The default is the tuning part. Use
``--held-back`` only for final scores, never while tuning: its report is
``report-<generator>-held-back``. Decks whose split isn't exact are left out;
``--all-splits`` scores them too (``report-<generator>-all-splits``). It needs the downloaded card data.
"""

import argparse
import sys
from pathlib import Path

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataError,
    installed_version,
)
from fab_sideboard_companion.importers.scoring.baselines import BASELINES
from fab_sideboard_companion.importers.scoring.folder import ScoringSetError, load_set
from fab_sideboard_companion.importers.scoring.parts import Part
from fab_sideboard_companion.importers.scoring.report import build_report
from fab_sideboard_companion.importers.scoring.score import (
    SetScore,
    Tally,
    card_roles,
    score_set,
)


def _rates(tally: Tally) -> str:
    shares = (tally.precision, tally.recall)
    return " / ".join("-" if share is None else f"{share:.1%}" for share in shares)


def _summary(name: str, score: SetScore) -> str:
    cards = score.cards
    return (
        f"{name}: {len(score.matchups)} matchups, precision / recall of cards in "
        f"{_rates(cards.cards_in)}, out {_rates(cards.cards_out)}"
    )


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--generator",
        action="append",
        choices=sorted(BASELINES),
        help="a generator to score; repeat it for more (default: all)",
    )
    parser.add_argument(
        "--held-back", action="store_true", help="score the held-back part instead"
    )
    parser.add_argument(
        "--all-splits", action="store_true", help="also use decks without exact split"
    )
    parser.add_argument(
        "--folder", type=Path, help="the scoring set (default: the user data folder's)"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Write the reports; return a process exit code."""
    args = _parse(argv)
    folder = args.folder or paths.scoring_dir()
    part = Part.HELD_BACK if args.held_back else Part.TUNING
    try:
        version = installed_version()
        database = CardDatabase.load(version)
        loaded = load_set(database, folder)
    except (CardDataError, ScoringSetError, OSError) as error:
        sys.stderr.write(f"score_plans: {error}\n")
        return 1
    for problem in loaded.problems:
        sys.stderr.write(f"Not used: {problem}\n")
    suffix = "-held-back" if args.held_back else ""
    suffix += "-all-splits" if args.all_splits else ""
    for name in args.generator or BASELINES:
        score = score_set(
            loaded.decks,
            BASELINES[name],
            part=part,
            all_splits=args.all_splits,
            roles=card_roles(database),
        )
        file = (folder / f"report-{name}{suffix}").with_suffix(".md")
        file.write_text(
            build_report(name, score, card_data=version), encoding="utf-8", newline="\n"
        )
        sys.stdout.write(f"{_summary(name, score)}\n  {file}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
