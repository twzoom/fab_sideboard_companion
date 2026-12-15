"""Render sample matchup PDFs from a fixture deck, to check the layout by eye.

Run it with ``uv run --extra pdf python scripts/render_sample_pdfs.py`` (the
installed card data and, on Windows, ``scripts/setup_pango.py`` are needed); it
writes ``words.pdf``, ``dots.pdf`` and ``number.pdf`` (the three pitch styles), all
with the default layout, into ``--out`` (default ``out/``).

It runs the real pipeline: the redacted exports of Deck 1 in
``tests/fixtures/fabrary/`` (card list txt, then decklist registration pdf for
the sideboard) go into a fresh database in a temporary folder, deleted at the
end (never the user's database). The matchups, notes, rules, statistic list and
one hero alias (``SAMPLE_ALIAS``) are made up.

Heroes are labeled as in the app's export: the prefilled aliases and the made-up
one, else the short name, else (an ambiguous short name) the full name.
"""

import argparse
import datetime as dt
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.changes.sync_confirm import confirm_sync
from fab_sideboard_companion.changes.sync_stage import stage_sync
from fab_sideboard_companion.changes.sync_target import NEW_DECK, SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    FlagLevel,
    Format,
    PdfSplitMode,
    Pitch,
    TurnOrder,
)
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_ALIASES,
    HeroNamer,
)
from fab_sideboard_companion.domain.loadout import NeedsChoice
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import (
    HeroScope,
    Line,
    Rule,
    Side,
    new_rule_id,
)
from fab_sideboard_companion.engine.validate import LEGALITY_CODES
from fab_sideboard_companion.importers import parse_exports
from fab_sideboard_companion.pdf.render import PrintInfo, make_pdf
from fab_sideboard_companion.pdf.settings import PdfPitch, PdfSettings
from fab_sideboard_companion.pdf.sheet import build_sheets
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import (
    dispose_engines,
    get_engine,
    get_session,
    upgrade_database,
)
from fab_sideboard_companion.store.resolution import current_tags, resolve_all

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlmodel import Session

    from fab_sideboard_companion.pdf.sheet import MatchupSheet

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "fabrary"
DECK_TEXT = FIXTURES / "deck1.txt"
DECK_PDF = FIXTURES / "deck1.pdf"


class SampleError(Exception):
    """The fixture deck or the sample plans no longer fit the card data."""


def _red(name: str) -> CardKey:
    return CardKey(name, Pitch.RED)


def _blue(name: str) -> CardKey:
    return CardKey(name, Pitch.BLUE)


ASTRAL = _red("Astral Etchings")
CHIMERA = _blue("Enigma Chimera")
MIRAGE = _blue("Shimmering Mirage")
CROWN = CardKey("Crown of Reflection")
FOOTSTEPS = CardKey("Phantasmal Footsteps")
REFRACTOR = CardKey("Reality Refractor")
BALANCE = CardKey("Balance of Justice")
GREAVES = CardKey("Lightning Greaves")
IRIS = CardKey("Iris of Reality")


def _swap(
    outs: dict[CardKey, int], ins: dict[CardKey, int] | None = None
) -> tuple[Line, ...]:
    """Return the deck-card lines that cut ``outs`` and bring in ``ins``."""
    cuts = [Line.card(Side.REMOVE, key, n) for key, n in outs.items()]
    adds = [Line.card(Side.ADD, key, n) for key, n in (ins or {}).items()]
    return (*cuts, *adds)


def _item_swap(old: CardKey, new: CardKey) -> tuple[Line, ...]:
    """Return the lines that swap the worn ``old`` item for ``new``."""
    return (Line.card(Side.REMOVE, old, 1), Line.card(Side.ADD, new, 1, old))


ROLE = "finisher"
STAT_TAGS = (
    "kw:arcane-barrier",
    "kw:go-again",
    "kw-unconditional:go-again",
    "kw-conditional:go-again",
    ROLE,
)
"""The sample deck's statistics: a loadout total, a keyword, its ways, a role tag."""

SAMPLE_ALIAS = "Big Stage"
"""A made-up alias for one sample opponent without a prefilled one."""


@dataclass(frozen=True, slots=True)
class _Plan:
    """One sample matchup: its note and its hero rule's lines.

    ``acknowledge`` False leaves its warnings open.
    """

    note: str
    lines: tuple[Line, ...] = ()
    turn_order: TurnOrder | None = None
    fat_deck: bool = False
    acknowledge: bool = True


# The default match deck has 63 cards (every non-sideboard deck card), so each
# plan that is not a fat deck cuts 3 more cards than it adds, down to 60 (but
# for the one that is left needing attention).
PLANS = (
    _Plan(
        "Race. Keep arcane damage in mind.\n"
        "Race them from the first turn and do not trade cards for chip damage.\n"
        "Pitch blue early so the second cycle holds the red attacks.\n"
        "Keep one defense reaction for the turn they go wide.",
        (
            *_swap(
                {_red("Sigil of Solace"): 3, _red("Sink Below"): 2},
                {ASTRAL: 2},
            ),
            *_item_swap(BALANCE, CROWN),
        ),
        turn_order=TurnOrder.FIRST,
    ),
    _Plan(
        "Block big, answer with auras.\n"
        "Their attacks are large and few. Block with two cards when the hit has "
        "an effect, otherwise take it and build auras.\n"
        "Do not leave Spectra attacks open into an empty hand.",
        (
            *_swap({_red("Gone in a Flash"): 3, _blue("Ripple Away"): 3}, {CHIMERA: 3}),
            *_item_swap(GREAVES, FOOTSTEPS),
        ),
    ),
    _Plan(
        "Swap to the Refractor.\n"
        "The long game favors you once two auras stick. Use the Refractor and "
        "keep the resource curve low.\n\n"
        "Turn plan: one aura per turn, attack only when it costs them a card.",
        (
            *_swap({_red("Sigil of Solace"): 3}),
            *_item_swap(IRIS, REFRACTOR),
        ),
        turn_order=TurnOrder.SECOND,
    ),
    _Plan(
        "Save defense reactions for the combo turn.",
        (
            *_swap(
                {_red("Sigil of Solace"): 3, _blue("Warmonger's Diplomacy"): 3},
                {MIRAGE: 3},
            ),
        ),
    ),
    # 61 cards without a fat deck, its warning left open: this one needs
    # attention and prints the marker.
    _Plan(
        "Not tested yet.",
        (*_swap({_red("Sink Below"): 2}),),
        acknowledge=False,
    ),
    # Only cards come in: a fat deck.
    _Plan(
        "Fatigue: bring everything blue.\n"
        "Go to fatigue. Every card that blocks for three comes in; do not draw "
        "faster than needed and count their remaining attacks each cycle.",
        (*_swap({}, {CHIMERA: 3, MIRAGE: 3}),),
        turn_order=TurnOrder.SECOND,
        fat_deck=True,
    ),
    # No changes: the whole main deck.
    _Plan(
        "Play the default deck.\n"
        "Nothing changes. Mulligan for an aura and a way to attack with it.",
        fat_deck=True,
    ),
    _Plan(
        "Go wide before they set up.\n"
        "They need two turns to set up. Spend whole hands on offense until their "
        "first big turn, then switch to blocking with the cards that do not fit "
        "the next attack.\n"
        "Phantasm matters: lead with the attack they cannot pop.\n"
        "Hold the Tunic counter for the turn you play two auras.",
        (
            *_swap(
                {_red("Shelter from the Storm"): 3, _red("Fate Foreseen"): 2},
                {ASTRAL: 2},
            ),
        ),
        turn_order=TurnOrder.FIRST,
    ),
    _Plan(
        "Respect the dominate attacks.\n"
        "Keep two blocking cards for dominate turns. Sink Below fixes the hand "
        "afterwards.\nAttack with one card when the rest has to block.",
        (
            *_swap(
                {_blue("Warmonger's Diplomacy"): 3, _red("Sigil of Solace"): 3},
                {CHIMERA: 3},
            ),
            *_item_swap(BALANCE, CROWN),
            *_item_swap(GREAVES, FOOTSTEPS),
        ),
    ),
    _Plan(
        "Pressure the arsenal.\n"
        "Their best turns start from arsenal. Force blocks early so they have to "
        "use it for defense.",
        (*_swap({_red("Fate Foreseen"): 3}),),
    ),
    _Plan(
        "Illusion mirror: pop first.\n"
        "Whoever keeps an aura wins. Save cheap attacks to destroy theirs and "
        "never attack into a six power block.\n\n"
        "If they hold four cards, expect the pop and attack with the smallest "
        "threat first.",
        (
            *_swap(
                {_red("Phantasmaclasm"): 3, _blue("Ripple Away"): 3},
                {MIRAGE: 3},
            ),
            *_item_swap(IRIS, REFRACTOR),
        ),
        turn_order=TurnOrder.SECOND,
    ),
    _Plan(
        "Count their damage, then race.\n"
        "Take small hits freely above twenty life. Below that, block fully and "
        "finish with Stardust Spike turns.",
        (*_swap({_red("Enlightened Strike"): 3}),),
    ),
)
"""The sample matchups, against the format's first heroes in card key order."""


def import_deck(session: Session, cards: CardDatabase) -> int:
    """Import the fixture deck's text, then its PDF's sideboard; return its id.

    Where the default loadout needs a choice, the first option of each is taken.

    Raises:
        SampleError: the default loadout no longer needs that choice.

    """
    text = DECK_TEXT.read_text(encoding="utf-8")
    staged = stage_sync(session, cards, parse_exports(cards, text=text), NEW_DECK)
    if not isinstance(staged.loadout, NeedsChoice):
        msg = "expected the text import to need a default loadout choice"
        raise SampleError(msg)
    choice = Counter(staged.loadout.fixed)
    choice.update(option.candidates[0] for option in staged.loadout.options)
    deck_id = confirm_sync(session, cards, staged, loadout_choice=dict(choice)).deck_id
    session.commit()
    pdf = parse_exports(cards, pdf=DECK_PDF)
    synced = stage_sync(
        session, cards, pdf, SyncTarget(deck_id), split_mode=PdfSplitMode.INFER
    )
    confirm_sync(session, cards, synced)
    session.commit()
    return deck_id


def add_matchups(session: Session, cards: CardDatabase, deck_id: int) -> None:
    """Add the sample matchups and their hero rules to the deck; commit."""
    deck = repo.get_deck(session, deck_id)
    heroes = cards.heroes(deck.format)
    if len(heroes) < len(PLANS):
        msg = f"only {len(heroes)} legal heroes for {len(PLANS)} sample matchups"
        raise SampleError(msg)
    for hero, plan in zip(heroes, PLANS, strict=False):
        plans.create_matchup(
            session,
            deck,
            Matchup(
                hero=hero.key,
                turn_order=plan.turn_order,
                note=plan.note,
                fat_deck=plan.fat_deck,
            ),
        )
        if plan.lines:
            rule = Rule(
                id=new_rule_id(),
                scope=HeroScope(hero=hero.key),
                lines=plan.lines,
                priority=0,
            )
            plans.add_rule_last(session, deck, rule)
    session.commit()


def acknowledge_warnings(
    session: Session, cards: CardDatabase, deck_id: int, today: dt.date
) -> None:
    """Acknowledge the matchups' warnings, as a user who reviewed them; commit.

    A plan with ``acknowledge`` False keeps its warnings open.

    Raises:
        SampleError: a rule no longer applies (an error flag).

    """
    deck = repo.get_deck(session, deck_id)
    heroes = cards.heroes(deck.format)
    unreviewed = {
        hero.key
        for hero, plan in zip(heroes, PLANS, strict=False)
        if not plan.acknowledge
    }
    for result in resolve_all(session, deck_id, cards, today=today):
        errors = [
            f.message
            for f in result.open_flags
            if f.level is FlagLevel.ERROR and f.code not in LEGALITY_CODES
        ]
        if errors:
            msg = f"the plan against {result.matchup.hero.name} fails: {errors}"
            raise SampleError(msg)
        if result.matchup.hero in unreviewed:
            continue
        warnings = frozenset(
            f.fingerprint for f in result.open_flags if f.level is FlagLevel.WARNING
        )
        matchup = result.matchup.replace(acknowledged_fingerprints=warnings)
        plans.save_matchup(session, deck, matchup)
    session.commit()


def add_stat_tags(session: Session, cards: CardDatabase, deck_id: int) -> None:
    """Give the deck a role tag and its statistic list; commit."""
    deck = repo.get_deck(session, deck_id)
    decklist = repo.latest_version(session, deck, cards)
    tags = current_tags(session, deck, decklist, cards)
    plans.save_tags(session, deck, tags.add_role_tag(CHIMERA, ROLE))
    plans.save_stat_tags(session, deck, STAT_TAGS)
    session.commit()


def alias_hero(cards: CardDatabase) -> str:
    """Return the sample opponent that gets ``SAMPLE_ALIAS``.

    The first one without a prefilled alias, so the card data's bans and
    Living Legend moves only change who it is.
    """
    opponents = cards.heroes(Format.CC)[: len(PLANS)]
    return next(
        hero.key.name
        for hero in opponents
        if DEFAULT_HERO_ALIASES.selected_alias(hero.key.name) is None
    )


def add_alias(session: Session, cards: CardDatabase) -> None:
    """Add ``SAMPLE_ALIAS`` (selected) to the prefilled aliases; commit."""
    heroes = {card.key.name for card in cards if card.is_hero}
    aliases = repo.get_hero_aliases(session)
    repo.set_hero_aliases(
        session,
        aliases.with_alias(alias_hero(cards), SAMPLE_ALIAS, heroes).with_selected(
            alias_hero(cards), SAMPLE_ALIAS
        ),
    )
    session.commit()


def sample_sheets(
    database: Path, cards: CardDatabase, today: dt.date
) -> tuple[tuple[MatchupSheet, ...], PrintInfo]:
    """Build the sample deck in the new file ``database``; return what to print."""
    upgrade_database(database)
    with get_session(get_engine(database)) as session:
        deck_id = import_deck(session, cards)
        add_matchups(session, cards, deck_id)
        add_stat_tags(session, cards, deck_id)
        acknowledge_warnings(session, cards, deck_id, today)
        add_alias(session, cards)
        deck = repo.get_deck(session, deck_id)
        decklist = repo.latest_version(session, deck, cards)
        namer = HeroNamer(
            cards.heroes(deck.format), repo.get_hero_aliases(session), today
        )
        sheets = build_sheets(
            resolve_all(session, deck_id, cards, today=today),
            deck_default=deck.turn_order_default,
            cards=cards,
            stat_tags=plans.load_stat_tags(session, deck),
            names=namer,
        )
        return sheets, PrintInfo(deck.name, namer.label(decklist.hero.name), today)


def render_samples(out: Path, cards: CardDatabase) -> None:
    """Write one sample PDF per pitch style into ``out`` and report them."""
    with tempfile.TemporaryDirectory(prefix="fab-sample-pdfs-") as folder:
        try:
            sheets, info = sample_sheets(
                Path(folder) / "sample.db", cards, dt.datetime.now().astimezone().date()
            )
        finally:
            dispose_engines()  # Windows can't delete an open database file.
    out.mkdir(parents=True, exist_ok=True)
    for name, pitch in (
        ("words", PdfPitch.TEXT),
        ("dots", PdfPitch.DOTS),
        ("number", PdfPitch.NUMBER),
    ):
        settings = PdfSettings.defaults().model_copy(update={"pitch": pitch})
        made = make_pdf(sheets, settings, info)
        target = out / f"{name}.pdf"
        target.write_bytes(made.pdf)
        sys.stdout.write(
            f"{target}: {made.page_count} page(s) at {settings.font_pt:g} pt\n"
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Render the sample PDFs; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument(
        "--out", type=Path, default=Path("out"), help="output folder (default: out/)"
    )
    args = parser.parse_args(argv)
    try:
        cards = CardDatabase.load(installed_version())
        render_samples(args.out, cards)
    except (CardDataMissingError, CardDataError, SampleError) as error:
        sys.stderr.write(f"render_sample_pdfs: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
