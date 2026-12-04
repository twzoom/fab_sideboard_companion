"""Sync confirmation (M1-M4): apply a staged sync.

``confirm_sync`` writes in the caller's transaction and never commits; it
refuses a stage that no longer matches the deck or the card data
(``StaleSyncError``: re-stage), a bad correction and an illegal loadout choice
(``SyncError``). A default loadout that needs a pick may be left open. Drop the stage after a confirm: a second
confirm of it is stale or a harmless no-op.

Rules (spec "Deck import & sync", owner decisions 2026-11-13):

* **Versions**: confirming adds a version only when the decklist differs
  from the last approved one; deck facts, link, loadout choice and card data
  version are applied either way.
"""

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.changes.sync_stage import (
    StaleSyncError,
    SyncError,
    deck_state,
    load_deck,
)
from fab_sideboard_companion.changes.sync_target import deck_id_of
from fab_sideboard_companion.domain.enums import PdfSplitMode
from fab_sideboard_companion.domain.loadout import DerivedLoadout, derive_default
from fab_sideboard_companion.store.plan_copy import copy_plan
from fab_sideboard_companion.store.repo import (
    add_version,
    create_deck,
    get_deck,
    latest_version_id,
    newest_deck_id,
    set_fabrary_name,
    set_hero,
    set_link,
    set_loadout_choice,
    set_modular_zones,
    set_pdf_split_mode,
    update_deck,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.sync_stage import LinkChange, StagedSync
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True)
class SyncResult:
    """What a confirmed sync wrote: the deck, its newest version, the link change.

    ``version_id`` is the deck's newest version: the one added, or the last
    approved one when the decklist did not change (``version_added`` False;
    a stage with left-out cards always adds one).
    ``link_change`` is ``None`` when no link changed.
    """

    deck_id: int
    version_id: int
    version_added: bool
    link_change: LinkChange | None = None


def _check_current(
    session: Session, database: CardDatabase, staged: StagedSync
) -> None:
    """Raise ``StaleSyncError`` when the stage no longer matches the store."""
    if database.version != staged.card_db_version:
        msg = (
            f"This sync was staged with card data {staged.card_db_version}, not "
            f"{database.version}; stage it again"
        )
        raise StaleSyncError(msg)
    if staged.before is not None:
        deck = load_deck(session, staged.before.deck_id, "deck")
        now = deck_state(session, deck)
        if staged.split_mode is None:  # no PDF: the split mode played no part
            now = replace(now, pdf_split_mode=staged.before.pdf_split_mode)
        if now != staged.before:
            msg = (
                f"{deck.name} changed since this sync was staged (a newer "
                "version, or another Fabrary name, format, hero, link, loadout choice, "
                "PDF split mode (with a PDF) or card data version); stage it again"
            )
            raise StaleSyncError(msg)
    else:
        newest = newest_deck_id(session)
        seen = staged.newest_deck_id
        if newest is not None and (seen is None or newest > seen):
            msg = (
                "A deck was saved since this new deck was staged (was it "
                "confirmed already?); stage it again"
            )
            raise StaleSyncError(msg)
        _check_copy_source(session, staged)


def _check_copy_source(session: Session, staged: StagedSync) -> None:
    """Raise ``StaleSyncError`` when the deck a new deck copies from is gone or changed hero."""
    if staged.copy_from is None:
        return
    source = load_deck(session, staged.copy_from, "deck to copy from")
    if source.hero_key != staged.decklist.hero:
        msg = f"{source.name} has another hero than the staged deck now; stage it again"
        raise StaleSyncError(msg)


def _pair_totals(deck: DeckList) -> dict[str, Counter[CardKey]]:
    return {
        "deck cards (main + sideboard)": deck.main + deck.side_cards,
        "equipment (main + sideboard)": deck.default_loadout + deck.side_equipment,
        "Demi-Heroes": deck.demi_heroes,
    }


def _check_correction(staged: DeckList, corrected: DeckList) -> None:
    """Raise ``SyncError`` unless ``corrected`` only moves cards main <-> side."""
    if corrected.hero != staged.hero:
        msg = (
            f"The corrected decklist's hero {corrected.hero} is not the staged "
            f"hero {staged.hero}"
        )
        raise SyncError(msg)
    before, after = _pair_totals(staged), _pair_totals(corrected)
    problems = [
        f"{key}: {after[what][key]} {what}, staged {counts[key]}"
        for what, counts in before.items()
        for key in sorted(set(counts) | set(after[what]))
        if counts[key] != after[what][key]
    ]
    if problems:
        msg = (
            "A correction may only move cards between main and sideboard: "
            + "; ".join(problems)
        )
        raise SyncError(msg)


def _check_choice(
    database: CardDatabase, decklist: DeckList, choice: LoadoutChoice
) -> None:
    """Raise ``SyncError`` unless ``choice`` is a legal default loadout.

    Legal: not empty, and ``derive_default`` equips exactly the chosen items
    (none dropped as not in the main equipment, none ignored as not fitting).
    """
    chosen = Counter(choice)
    if not chosen or any(count < 1 for count in chosen.values()):
        msg = "A default loadout choice needs at least one item, each count >= 1"
        raise SyncError(msg)
    result = derive_default(decklist.default_loadout, database, decklist.hero, choice)
    if (
        not isinstance(result, DerivedLoadout)
        or result.dropped
        or Counter(result.loadout.items) != chosen
    ):
        listed = ", ".join(f"{key} x{count}" for key, count in sorted(chosen.items()))
        msg = (
            "The default loadout choice must be part of the main-deck equipment "
            f"and fit the hero's slots: {listed}"
        )
        raise SyncError(msg)


def validate_sync(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    *,
    decklist: DeckList | None = None,
    loadout_choice: LoadoutChoice | None = None,
) -> DeckList:
    """Run every check of ``confirm_sync``, write nothing, return the final decklist.

    Raises what ``confirm_sync`` raises before its first write.
    """
    _check_current(session, database, staged)
    final = staged.decklist
    if decklist is not None:
        _check_correction(staged.decklist, decklist)
        final = decklist
    if loadout_choice is not None:
        _check_choice(database, final, loadout_choice)
    return final


def _write_loadout(
    session: Session, deck: Deck, staged: StagedSync, choice: LoadoutChoice | None
) -> None:
    """Store a given choice; a hero change clears the choice and modular slots."""
    if choice is not None or staged.hero_change is not None:
        set_loadout_choice(session, deck, choice)
    if staged.hero_change is not None:
        set_modular_zones(session, deck, ())


def save_modular_zones(
    session: Session, deck_id: int, zones: ModularZones | None
) -> None:
    """Store the modular slots answered with a sync (``None``: keep); flush.

    Written after ``confirm_sync`` in the same transaction. The slots are a
    placement preference (``Loadout.preferred``): never checked, never a change
    of the loadout's items.
    """
    if zones is not None:
        set_modular_zones(session, get_deck(session, deck_id), zones)


def confirm_sync(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    *,
    decklist: DeckList | None = None,
    loadout_choice: LoadoutChoice | None = None,
) -> SyncResult:
    """Apply ``staged`` in the caller's transaction; flush, never commit.

    Creates the deck (new, with its Fabrary name) or applies the staged hero,
    Fabrary name and format changes (the own name never changes); adds the decklist as the newest version unless it equals the
    last approved one and the stage left no stored card out; applies the link rule (``set_link``); sets
    ``card_db_version``. ``database`` is the card data the stage was built
    with. ``decklist`` is the user's corrected split: the same cards per key
    as ``staged.decklist``, only moved between main and sideboard (deck
    cards, or equipment). ``loadout_choice`` is stored as the deck's default
    loadout choice when given; without one the stored choice stays, except
    that a hero change clears it. A main equipment that needs a pick may stay
    open (``submit_sync`` holds such a sync back for review). A new deck's PDF
    split mode is saved as ``KEEP``. Every check runs before the first write.
    On any error the caller rolls back.

    Raises:
        StaleSyncError: ``database`` is another card data version; the deck
            was deleted, has a newer version, or changed Fabrary name, format,
            hero, link, loadout choice, PDF split mode or card data version;
            for a new deck, a newer deck was saved
            (e.g. this stage was confirmed already).
            for a new deck that copies a plan, the source deck is gone or has
            another hero now.
        SyncError: the correction changes more than the split; the loadout
            choice is empty, not part of the main equipment or does not fit.

    """
    final = validate_sync(
        session, database, staged, decklist=decklist, loadout_choice=loadout_choice
    )
    version_added = True
    if staged.before is None:
        deck = create_deck(
            session,
            name=staged.name,
            deck_format=staged.format,
            decklist=final,
            card_db_version=staged.card_db_version,
        )
        if staged.fabrary_name is not None:
            set_fabrary_name(session, deck, staged.fabrary_name)
        if staged.copy_from is not None:
            copy_plan(session, get_deck(session, staged.copy_from), deck)
        set_pdf_split_mode(session, deck, PdfSplitMode.KEEP)
    else:
        deck = get_deck(session, staged.before.deck_id)
        if staged.hero_change is not None:
            set_hero(session, deck, final.hero)
        version_added = final != staged.previous or bool(staged.left_out)
        if version_added:
            add_version(session, deck, final)
        update_deck(
            session,
            deck,
            deck_format=staged.format,
            card_db_version=staged.card_db_version,
        )
        if staged.fabrary_name_change is not None:
            set_fabrary_name(session, deck, staged.fabrary_name)
    if staged.split_mode_change is not None:
        set_pdf_split_mode(session, deck, staged.split_mode_change)
    link = staged.link_change
    if link is not None:
        set_link(session, deck, link.link)
    _write_loadout(session, deck, staged, loadout_choice)
    version_id = latest_version_id(session, deck)
    return SyncResult(deck_id_of(deck), version_id, version_added, link)
