"""Shared test factories and card data helpers."""

import csv
import datetime as dt
import hashlib
import json
import os
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDatabase,
    card_data_version,
    hash_file_content,
)
from fab_sideboard_companion.cards.review import UnreviewedTerms, format_report
from fab_sideboard_companion.cards.schema import load_raw_cards
from fab_sideboard_companion.domain.cards import Card, CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import EquipZone, Format, HandUse, Pitch
from fab_sideboard_companion.domain.loadout import Loadout
from fab_sideboard_companion.domain.rules import Line, Side

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.schema import RawCard
    from fab_sideboard_companion.importers.fabrary.text import FabraryTextExport

RELEASED = dt.date(2019, 10, 11)
"""The default release date of ``make_card`` cards (Welcome to Rathe): released."""


def cut(key: CardKey, count: int = 1) -> Line:
    """Build a line that removes ``count`` copies of a card."""
    return Line.card(Side.REMOVE, key, count)


def put(key: CardKey, count: int = 1, replaces: CardKey | None = None) -> Line:
    """Build a line that adds ``count`` copies of a card (``replaces``: its swap)."""
    return Line.card(Side.ADD, key, count, replaces)


def cut_tag(tag: str, count: int = 1, *, concentrate: bool = False) -> Line:
    """Build a line that removes ``count`` cards that match ``tag``."""
    return Line.tag(Side.REMOVE, tag, count, concentrate=concentrate)


def put_tag(tag: str, count: int = 1) -> Line:
    """Build a line that adds ``count`` cards that match ``tag``."""
    return Line.tag(Side.ADD, tag, count)


def deck_swap(
    outs: Mapping[CardKey, int] | None = None, ins: Mapping[CardKey, int] | None = None
) -> tuple[Line, ...]:
    """Build the deck lines that remove ``outs`` and add ``ins`` (card: count)."""
    return tuple(cut(k, n) for k, n in sorted((outs or {}).items())) + tuple(
        put(k, n) for k, n in sorted((ins or {}).items())
    )


def tag_swap(
    cut_tag_name: str, add_tag: str, count: int = 1, *, concentrate: bool = False
) -> tuple[Line, Line]:
    """Build the two lines of a tag swap: ``count`` cards out, ``count`` in."""
    return (
        cut_tag(cut_tag_name, count, concentrate=concentrate),
        put_tag(add_tag, count),
    )


def swap_lines(out: CardKey, added: CardKey, count: int = 1) -> tuple[Line, Line]:
    """Build the two lines of a swap: ``added`` takes the place of ``out``."""
    return (cut(out, count), put(added, count, replaces=out))


def make_card(
    name: str = "Test Card", pitch: Pitch = Pitch.RED, /, **overrides: object
) -> Card:
    """Build a Card with neutral defaults; ``overrides`` replace single fields.

    The card is released (``RELEASED``); pass ``release_date=None`` for a card
    whose release date is unknown (it counts as unreleased).
    """
    fields: dict[str, object] = {
        "key": CardKey(name, pitch),
        "cost": None,
        "power": None,
        "defense": None,
        "types": frozenset(),
        "keywords": frozenset(),
        "classes": frozenset(),
        "talents": frozenset(),
        "hybrid_supertypes": (),
        "essence": frozenset(),
        "named_heroes": frozenset(),
        "legendary": False,
        "equip_zone": None,
        "hand_use": None,
        "is_back_face": False,
        "living_legend": False,
        "legality": {Format.CC: True},
        "banned": {},
        "release_date": RELEASED,
    }
    return Card.model_validate(fields | overrides)


SAMPLE_CARDS_CSV = Path(__file__).parent / "fixtures" / "cards_sample.csv"
"""Real English rows of the card vault CSV (the ``card_db`` fixture's cards)."""


REQUIRE_CARD_DATA = "FAB_REQUIRE_CARD_DATA"
"""Set to ``1`` to fail, not skip, tests that need the downloaded data (local)."""


NEW_TERMS_CARD = "A Drop in the Ocean"
"""The sample card that ``csv_with_new_terms`` gives new terms."""


def csv_with_new_terms(path: Path) -> Path:
    """Copy the sample CSV, giving one card new terms of every kind.

    A type word, a bold term, a rarity and an unreviewed keyword mention
    (``banish a spell with **go-again**``).
    """
    with SAMPLE_CARDS_CSV.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames or []
        rows = list(reader)
    for row in rows:
        if row["face_1_name"] == NEW_TERMS_CARD:
            row["rarity"] = "zzz-rarity"
            for column in ("face_1_true_typebox", "face_1_typebox"):
                row[column] += " Zorkword"
            for column in ("face_1_true_textbox", "face_1_rules_text"):
                row[column] += (
                    "{br}**Frobnicate** a card.{br}Banish a spell with **Go again**."
                )
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def warn_unreviewed(terms: UnreviewedTerms) -> None:
    """Warn about the terms the owner has not reviewed yet; silent when none.

    A local run on new card data shows the warning, it does not fail
    (``cards/review.py``).
    """
    if terms:
        warnings.warn(
            "unreviewed card-data terms:\n" + format_report(terms, limit=5),
            UserWarning,
            stacklevel=2,
        )


def no_card_data() -> NoReturn:
    """Skip a test that needs the downloaded card data, or fail it on request.

    CI has no card data (fabtcg.com refuses its runners; owner decision), so
    the real-data tests skip there and run only locally. Locally,
    ``FAB_REQUIRE_CARD_DATA=1`` makes a missing download an error, so the
    full-suite run before a task's final commit can't pass by skipping them.
    """
    msg = "card data not downloaded (scripts/fetch_cards.py)"
    if os.environ.get(REQUIRE_CARD_DATA) == "1":
        pytest.fail(f"{msg}; {REQUIRE_CARD_DATA}=1 requires it")
    pytest.skip(msg)


def write_pre_living_legend_data(data_dir: Path) -> str:
    """Write the sample card data as fetched before Living Legend support.

    Its ``legality.json`` has no Living Legend lists; the hashes are right.
    Returns the version, the folder ``<data_dir>/<version>/``.
    """
    fixtures = Path(__file__).parent / "fixtures"
    legality = json.loads((fixtures / "legality_sample.json").read_bytes())
    del legality["policy"]["ll_banned"], legality["policy"]["ll_restricted"]
    files = {
        CARD_FILE: (fixtures / "cards_sample.csv").read_bytes(),
        LEGALITY_FILE: json.dumps(legality).encode(),
    }
    sums = hash_file_content(files)
    version = card_data_version(dt.date(2026, 11, 15), hashlib.sha256(sums).hexdigest())
    folder = data_dir / version
    folder.mkdir(parents=True)
    for name, content in (files | {HASH_FILE: sums}).items():
        (folder / name).write_bytes(content)
    return version


def hero_texts(path: Path) -> dict[str, str]:
    """Map hero names (fronts and back faces) to their text, without bold marks."""
    return hero_texts_of(load_raw_cards(path))


def hero_texts_of(raws: Iterable[RawCard]) -> dict[str, str]:
    """Like ``hero_texts`` for rows already read (the ``downloaded_hero_texts`` fixture)."""
    texts: dict[str, str] = {}
    for raw in raws:
        for face in (raw.front, raw.back):
            if face is not None and "Hero" in face.typebox.split():
                texts.setdefault(face.name, face.textbox.replace("**", ""))
    return texts


# --- A legal sample deck for matchup validation -------------------------------

SAMPLE_HERO = CardKey("Gravy Bones, Shipwrecked Looter")
"""The hero of ``clean_decklist`` (a sample card)."""

FILLER_PITCHES = (Pitch.RED,) * 8 + (Pitch.YELLOW,) * 6 + (Pitch.BLUE,) * 6
"""Pitch of each of the twenty filler deck cards (8 red, 6 yellow, 6 blue)."""

FILLERS = tuple(CardKey(f"Filler {n:02d}", p) for n, p in enumerate(FILLER_PITCHES))
SIDE_FILLERS = (
    CardKey("Side Filler 0", Pitch.RED),
    CardKey("Side Filler 1", Pitch.BLUE),
)
"""Deck cards in the sideboard of ``clean_decklist``."""

OUTSIDER = CardKey("Outsider", Pitch.RED)
"""A CC-legal deck card that is not in the decklist."""
FUTURE = CardKey("Future Card", Pitch.RED)
UNDATED = CardKey("Undated Card", Pitch.RED)
"""In the sideboard: unreleased with a date (``FUTURE_DATE``), and with none."""
FUTURE_DATE = dt.date(2027, 1, 1)

LOADOUT_HEAD = CardKey("Filler Head")
LOADOUT_CHEST = CardKey("Filler Chest")
LOADOUT_ARMS = CardKey("Filler Arms")
LOADOUT_LEGS = CardKey("Filler Legs")
LOADOUT_BLADE_A = CardKey("Filler Blade A")
LOADOUT_BLADE_B = CardKey("Filler Blade B")
SPARE_HEAD = CardKey("Spare Head")
"""Sideboard equipment of ``clean_decklist``."""
OUTSIDER_HEAD = CardKey("Outsider Head")
BANNED_HEAD = CardKey("Banned Head")
FUTURE_HEAD = CardKey("Future Head")
"""Sideboard head items: banned in CC, and released on ``FUTURE_DATE``."""
"""A CC-legal head item that is not in the decklist."""

_ZONES = {
    LOADOUT_HEAD: EquipZone.HEAD,
    SPARE_HEAD: EquipZone.HEAD,
    OUTSIDER_HEAD: EquipZone.HEAD,
    BANNED_HEAD: EquipZone.HEAD,
    FUTURE_HEAD: EquipZone.HEAD,
    LOADOUT_CHEST: EquipZone.CHEST,
    LOADOUT_ARMS: EquipZone.ARMS,
    LOADOUT_LEGS: EquipZone.LEGS,
}


def clean_card_db(base: CardDatabase) -> CardDatabase:
    """Return ``base`` plus filler cards that make a legal 60-card CC deck.

    The sample data alone has too few CC-legal cards (and three Legendary).
    Adds ``FILLERS`` (deck cards), ``SIDE_FILLERS``, ``OUTSIDER``, ``FUTURE``
    (released on ``FUTURE_DATE``), ``UNDATED`` (no release date) and the
    equipment ``LOADOUT_*``, ``SPARE_HEAD`` and ``OUTSIDER_HEAD``.
    """
    action = frozenset({"action"})
    extra = [
        make_card(k.name, k.pitch, types=action)
        for k in (*FILLERS, *SIDE_FILLERS, OUTSIDER)
    ]
    extra.append(
        make_card(FUTURE.name, FUTURE.pitch, types=action, release_date=FUTURE_DATE)
    )
    extra.append(
        make_card(UNDATED.name, UNDATED.pitch, types=action, release_date=None)
    )
    extra.extend(
        make_card(
            key.name,
            Pitch.WHITE,
            types=frozenset({"equipment", zone.value}),
            equip_zone=zone,
            banned={Format.CC: True} if key == BANNED_HEAD else {},
            release_date=FUTURE_DATE if key == FUTURE_HEAD else RELEASED,
        )
        for key, zone in _ZONES.items()
    )
    extra.extend(
        make_card(
            key.name,
            Pitch.WHITE,
            types=frozenset({"weapon", "1h"}),
            hand_use=HandUse.ONE_HANDED,
        )
        for key in (LOADOUT_BLADE_A, LOADOUT_BLADE_B)
    )
    cards = {card.key: card for card in base} | {card.key: card for card in extra}
    return CardDatabase(cards, version=base.version)


FUTURE_HERO = CardKey("Future Hero")
UNDATED_HERO = CardKey("Undated Hero")
SOON_HERO = CardKey("Soon Hero")
"""Unreleased heroes: released on ``FUTURE_DATE``, never, and ``SOON_DATE``."""
SOON_DATE = dt.date(2026, 12, 15)


def unreleased_hero_db(base: CardDatabase) -> CardDatabase:
    """Return ``base`` plus the CC-legal ``FUTURE_``, ``UNDATED_`` and ``SOON_HERO``."""
    releases = {FUTURE_HERO: FUTURE_DATE, UNDATED_HERO: None, SOON_HERO: SOON_DATE}
    extra = {
        key: make_card(
            key.name,
            Pitch.WHITE,
            types=frozenset({"hero"}),
            legality={Format.CC: True},
            release_date=release_date,
        )
        for key, release_date in releases.items()
    }
    cards = {card.key: card for card in base} | extra
    return CardDatabase(cards, version=base.version)


def clean_decklist(db: CardDatabase) -> DeckList:
    """Return a legal CC decklist (``db`` from ``clean_card_db``).

    A 60-card main (three copies of each filler), two sideboard fillers, one
    unreleased and one undated card, a full default loadout (head, chest, arms,
    legs, two one-handed weapons) and ``SPARE_HEAD`` as sideboard equipment.
    Its default configuration validates with no flags.
    """
    return DeckList(
        SAMPLE_HERO,
        db,
        main=dict.fromkeys(FILLERS, 3),
        side_cards={**dict.fromkeys(SIDE_FILLERS, 2), FUTURE: 1, UNDATED: 1},
        default_loadout=dict.fromkeys(
            (
                LOADOUT_HEAD,
                LOADOUT_CHEST,
                LOADOUT_ARMS,
                LOADOUT_LEGS,
                LOADOUT_BLADE_A,
                LOADOUT_BLADE_B,
            ),
            1,
        ),
        side_equipment=dict.fromkeys((SPARE_HEAD, BANNED_HEAD, FUTURE_HEAD), 1),
    )


CLEAN_LOADOUT = Loadout(
    head=LOADOUT_HEAD,
    chest=LOADOUT_CHEST,
    arms=LOADOUT_ARMS,
    legs=LOADOUT_LEGS,
    hands=(LOADOUT_BLADE_A, LOADOUT_BLADE_B),
)
"""The full default loadout of ``clean_decklist``."""


# --- Hero legality and a Silver Age sample deck -------------------------------


def cc_legal_heroes(db: CardDatabase, *names: str) -> CardDatabase:
    """Return ``db`` with the named heroes CC legal, not banned or Living Legend.

    For tests that use a sample hero as a plain CC opponent.
    """
    cards = {card.key: card for card in db}
    for name in names:
        hero = db.get(CardKey(name))
        cards[hero.key] = hero.model_copy(
            update={
                "legality": hero.legality | {Format.CC: True},
                "banned": hero.banned | {Format.CC: False},
                "living_legend": False,
            }
        )
    return CardDatabase(cards, version=db.version)


SAGE_HERO = CardKey("Puffin")
"""The hero of ``sage_decklist`` (a sample card: young, SAGE legal)."""

_SAGE_LOADOUT = (
    LOADOUT_HEAD,
    LOADOUT_CHEST,
    LOADOUT_ARMS,
    LOADOUT_LEGS,
    LOADOUT_BLADE_A,
    LOADOUT_BLADE_B,
)


def sage_card_db(base: CardDatabase) -> CardDatabase:
    """Return ``clean_card_db(base)`` with a Silver Age deck's cards made legal.

    ``FILLERS``, ``SIDE_FILLERS``, the ``LOADOUT_*`` equipment and
    ``SPARE_HEAD`` become legal in CC and SAGE (in this database only).
    """
    db = clean_card_db(base)
    cards = {card.key: card for card in db}
    for key in (*FILLERS, *SIDE_FILLERS, *_SAGE_LOADOUT, SPARE_HEAD):
        cards[key] = cards[key].model_copy(
            update={"legality": {Format.CC: True, Format.SAGE: True}}
        )
    return CardDatabase(cards, version=db.version)


def sage_decklist(db: CardDatabase) -> DeckList:
    """Return a legal SAGE decklist (``db`` from ``sage_card_db``).

    A 40-card main (two copies of each filler), one copy of each sideboard
    filler, a full default loadout and ``SPARE_HEAD`` as sideboard equipment.
    It is under the decklist maximum, and its default configuration validates
    with no flags.
    """
    return DeckList(
        SAGE_HERO,
        db,
        main=dict.fromkeys(FILLERS, 2),
        side_cards=dict.fromkeys(SIDE_FILLERS, 1),
        default_loadout=dict.fromkeys(_SAGE_LOADOUT, 1),
        side_equipment={SPARE_HEAD: 1},
    )


def export_cards(export: FabraryTextExport) -> dict[CardKey, int]:
    """Return a parsed card list txt's whole decklist as counts."""
    return {line.key: line.count for line in export.lines}
