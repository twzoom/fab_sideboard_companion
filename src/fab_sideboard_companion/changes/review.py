"""The sync review: stage it, keep it across restarts, open it (spec "Change handling").

``submit_sync`` is the one way a sync (or a deck page edit) is saved. A new deck,
a hero change and a sync that changes no matchup's result are applied at once
(``Applied``); any other existing-deck sync, and one that leaves a default
loadout pick open (``answer_pick``), is stored as a pending review (``Pending``): the
staged sync as JSON (``PendingStage``) plus the user's choices in their own
rows (``store/pending.py``). Until ``review_apply.apply_review`` approves it,
nothing of the deck changes: matchups and the PDF keep using the last approved
version, and the deck is shown as "review pending" (#30).

``open_review`` recomputes everything from the stored stage each time (store
intent, compute results): the old state (the stored deck), the new one (with the
stage's decklist), the chosen fixes (``with_fixes``), the causes, breaks and
every matchup's Preserve result. The review shown is exactly the one applied.
A stored choice or fix that no longer matches (a cause, matchup, rule or break
that is gone, or a Preserve no longer offered) is ignored, never an error.

A card data update leaves a pending review in place; ``open_review`` then
re-stages it against the new card data (``PendingUnreadableError`` when the
stage's cards no longer fit: discard it with ``discard_pending``). Any other
change to the deck since the stage makes it stale (``StaleSyncError``).

``PendingStage`` holds card and deck-fact text only; the importer warnings it
keeps are card and line text, never a decklist registration pdf's page 1.
"""

import logging
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, ValidationError

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes import new_cards
from fab_sideboard_companion.changes.breaks import Fix, find_breaks
from fab_sideboard_companion.changes.causes import analyze
from fab_sideboard_companion.changes.change_log import (
    BreakEntry,
    CauseEntry,
    FixEntry,
    MatchupEntry,
    SyncEntry,
    add_entry,
)
from fab_sideboard_companion.changes.deck_edit import edited
from fab_sideboard_companion.changes.diff import diff
from fab_sideboard_companion.changes.preserve import PreserveInputs, preserve
from fab_sideboard_companion.changes.sync_confirm import (
    confirm_sync,
    save_modular_zones,
    validate_sync,
)
from fab_sideboard_companion.changes.sync_stage import (
    DeckState,
    StagedSync,
    StaleSyncError,
    SyncError,
    deck_state,
    load_deck,
    previous_of,
)
from fab_sideboard_companion.changes.sync_target import SyncTarget
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList, DeckListError, DeckZone
from fab_sideboard_companion.domain.enums import (
    Choice,
    EquipZone,
    Format,
    PdfSplitMode,
)
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.matching import rule_label
from fab_sideboard_companion.importers.fabrary.deck import SplitNote, SplitNoteKind
from fab_sideboard_companion.store import pending, plans
from fab_sideboard_companion.store.pending import StoredFix
from fab_sideboard_companion.store.resolution import load_inputs

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Mapping

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.changes.breaks import BreakReport, RuleBreak
    from fab_sideboard_companion.changes.causes import Cause, ReviewAnalysis
    from fab_sideboard_companion.changes.preserve import PreserveResult
    from fab_sideboard_companion.changes.sync_confirm import SyncResult
    from fab_sideboard_companion.domain.loadout import LoadoutChoice, ModularZones
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.deck_resolution import DeckInputs
    from fab_sideboard_companion.store.models import Deck

_LOG = logging.getLogger(__name__)


class PendingUnreadableError(SyncError):
    """The stored review can't be read with the current model or card data."""


class ReviewPendingError(SyncError):
    """The deck already has a pending review: apply or discard it first."""


class NoPendingReviewError(SyncError):
    """The deck has no pending review."""


class LoadoutPickNeededError(SyncError):
    """The pending stage's default loadout needs a pick (``answer_pick``)."""


class _Stored(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class StoredBefore(_Stored):
    """The deck as staged (``DeckState``), for the stale check."""

    deck_id: int
    version_id: int
    fabrary_name: str | None
    format: Format
    hero: CardKey
    fabrary_link: str | None
    loadout_choice: tuple[tuple[CardKey, int], ...] | None
    card_db_version: str
    pdf_split_mode: PdfSplitMode
    modular_zones: tuple[tuple[EquipZone, CardKey], ...] = ()


class StoredCard(_Stored):
    """``count`` copies of ``key`` in one zone of the staged decklist."""

    zone: DeckZone
    key: CardKey
    count: int


class StoredNote(_Stored):
    """A split note the review shows."""

    kind: SplitNoteKind
    message: str
    key: CardKey | None = None
    count: int = 0


class PendingStage(_Stored):
    """A staged sync of an existing deck, as stored.

    ``cards`` is the final decklist (the user's corrected split included),
    ``loadout_choice`` the final default loadout choice and ``modular_zones``
    the final modular slots (``None`` keeps the stored ones). Everything else of a ``StagedSync`` is rebuilt on opening.
    """

    before: StoredBefore
    name: str
    fabrary_name: str | None
    format: Format
    hero: CardKey
    cards: tuple[StoredCard, ...]
    split_mode: PdfSplitMode | None
    pdf_has_matchups: bool
    deck_link: str | None
    card_db_version: str
    warnings: tuple[str, ...]
    split_notes: tuple[StoredNote, ...]
    loadout_choice: tuple[tuple[CardKey, int], ...] | None
    modular_zones: tuple[tuple[EquipZone, CardKey], ...] | None = None


def _cards(decklist: DeckList) -> tuple[StoredCard, ...]:
    return tuple(
        StoredCard(zone=zone, key=key, count=count)
        for zone in DeckZone
        for key, count in sorted(getattr(decklist, zone.value).items())
    )


def _stage_of(staged: StagedSync, final: DeckList, answers: Answers) -> PendingStage:
    before = staged.before
    loadout_choice = answers.loadout_choice
    if before is None:
        msg = "A new deck is never staged for review"
        raise ValueError(msg)
    return PendingStage(
        before=StoredBefore(
            deck_id=before.deck_id,
            version_id=before.version_id,
            fabrary_name=before.fabrary_name,
            format=before.format,
            hero=before.hero,
            fabrary_link=before.fabrary_link,
            loadout_choice=before.loadout_choice,
            card_db_version=before.card_db_version,
            pdf_split_mode=before.pdf_split_mode,
            modular_zones=before.modular_zones,
        ),
        name=staged.name,
        fabrary_name=staged.fabrary_name,
        format=staged.format,
        hero=final.hero,
        cards=_cards(final),
        split_mode=staged.split_mode,
        pdf_has_matchups=staged.pdf_has_matchups,
        deck_link=staged.deck_link,
        card_db_version=staged.card_db_version,
        warnings=staged.warnings,
        split_notes=tuple(
            StoredNote(kind=n.kind, message=n.message, key=n.key, count=n.count)
            for n in staged.split_notes
        ),
        loadout_choice=(
            None if loadout_choice is None else tuple(sorted(loadout_choice.items()))
        ),
        modular_zones=answers.modular_zones,
    )


def _matches(stage: PendingStage, now: DeckState) -> bool:
    """Whether the deck is as staged (its card data version may have moved)."""
    stored = stage.before
    expected = DeckState(
        deck_id=stored.deck_id,
        version_id=stored.version_id,
        name=now.name,
        fabrary_name=stored.fabrary_name,
        format=stored.format,
        hero=stored.hero,
        fabrary_link=stored.fabrary_link,
        loadout_choice=stored.loadout_choice,
        card_db_version=stored.card_db_version,
        pdf_split_mode=stored.pdf_split_mode,
        modular_zones=stored.modular_zones,
    )
    actual = replace(now, card_db_version=stored.card_db_version)
    if stage.split_mode is None:  # no PDF: the split mode played no part
        actual = replace(actual, pdf_split_mode=stored.pdf_split_mode)
    return actual == expected


def _staged_of(
    session: Session, deck: Deck, database: CardDatabase, stage: PendingStage
) -> StagedSync:
    """Rebuild the ``StagedSync`` of ``stage`` against ``database``."""
    now = deck_state(session, deck)
    if not _matches(stage, now):
        msg = (
            f"{deck.name} changed since this sync was staged (a newer version, "
            "or another Fabrary name, format, hero, link, loadout choice or PDF "
            "split mode); discard the review and stage the export again"
        )
        raise StaleSyncError(msg)
    zones: dict[str, Counter[CardKey]] = {zone.value: Counter() for zone in DeckZone}
    for card in stage.cards:
        zones[card.zone.value][card.key] += card.count
    try:
        decklist = DeckList(stage.hero, database, **zones)
        previous = previous_of(session, deck, database)
    except (DeckListError, UnknownCardError, SyncError) as error:
        msg = f"The pending review no longer fits the card data {database.version}: {error}"
        raise PendingUnreadableError(msg) from error
    kept = None if now.loadout_choice is None else dict(now.loadout_choice)
    return StagedSync(
        target=SyncTarget(now.deck_id),
        before=now,
        previous=previous.decklist,
        name=stage.name,
        fabrary_name=stage.fabrary_name,
        format=stage.format,
        decklist=decklist,
        diff=diff(previous.decklist, decklist),
        split_notes=tuple(
            SplitNote(n.kind, n.message, n.key, n.count) for n in stage.split_notes
        ),
        warnings=stage.warnings,
        split_mode=stage.split_mode,
        pdf_has_matchups=stage.pdf_has_matchups,
        deck_link=stage.deck_link,
        loadout=derive_default(
            decklist.default_loadout,
            database,
            decklist.hero,
            kept,
            now.modular_zones,
        ),
        card_db_version=_version(database),
        newest_deck_id=None,
        left_out=previous.left_out,
    )


def _version(database: CardDatabase) -> str:
    if not database.version:
        msg = "The card database has no version; load it with CardDatabase.load"
        raise ValueError(msg)
    return database.version


def _needs_pick(database: CardDatabase, inputs: DeckInputs) -> bool:
    """Whether the default loadout of ``inputs`` overflows without a choice."""
    decklist = inputs.decklist
    derived = derive_default(
        decklist.default_loadout, database, decklist.hero, inputs.loadout_choice
    )
    return isinstance(derived, NeedsChoice)


def _load_stage(
    session: Session, database: CardDatabase, deck: Deck
) -> tuple[PendingStage, StagedSync]:
    """Return the deck's pending stage, stored and rebuilt (see ``open_review``)."""
    raw = pending.load_pending(session, deck)
    if raw is None:
        msg = f"{deck.name} has no pending review"
        raise NoPendingReviewError(msg)
    try:
        stage = PendingStage.model_validate_json(raw)
    except ValidationError as error:
        _LOG.warning("Unreadable pending review of deck %s", deck.id)
        msg = "The stored review can't be read any more; discard it and stage again"
        raise PendingUnreadableError(msg) from error
    return stage, _staged_of(session, deck, database, stage)


def _pick_open(stage: PendingStage, staged: StagedSync) -> bool:
    # ``staged.loadout`` is derived with the stored deck's kept choice.
    return stage.loadout_choice is None and isinstance(staged.loadout, NeedsChoice)


def pending_pick(
    session: Session, database: CardDatabase, deck_id: int
) -> StagedSync | None:
    """Return the pending stage whose default loadout waits for a pick, else ``None``.

    Raises:
        PendingUnreadableError, StaleSyncError: see ``open_review``.

    """
    deck = load_deck(session, deck_id, "deck")
    if pending.load_pending(session, deck) is None:
        return None
    stage, staged = _load_stage(session, database, deck)
    return staged if _pick_open(stage, staged) else None


def answer_pick(
    session: Session,
    database: CardDatabase,
    deck_id: int,
    answers: Answers,
    *,
    today: dt.date,
) -> Applied | Pending:
    """Answer the pending stage's open loadout pick and submit the sync again.

    ``answers`` holds the pick (``loadout_choice``, required) and any other
    edit made with it: cards moved between main and sideboard (which saves the
    split mode ``KEEP``) and modular slots. Then the sync is applied at once or
    stays a pending review (``submit_sync``).

    Raises:
        SyncError: no pick is open, or the choice is illegal (nothing is written).
        PendingUnreadableError, StaleSyncError: see ``open_review``.

    """
    staged = pending_pick(session, database, deck_id)
    if staged is None:
        msg = "No default loadout pick is open"
        raise SyncError(msg)
    if answers.loadout_choice is None:
        msg = "The open default loadout pick needs a choice"
        raise SyncError(msg)
    validate_sync(
        session,
        database,
        staged,
        decklist=answers.decklist,
        loadout_choice=answers.loadout_choice,
    )
    if answers.decklist is not None:
        staged = edited(staged, answers.decklist)
    pending.delete_pending(session, load_deck(session, deck_id, "deck"))
    return submit_sync(session, database, staged, answers, today=today)


def cause_ref(cause: Cause) -> str:
    """Return the stable text naming ``cause`` (a stored choice's key, a log line)."""
    parts = [cause.kind.value, "-" if cause.key is None else str(cause.key)]
    parts += [f"{d.key}:{d.zone.value}{d.delta:+d}" for d in cause.deltas]
    change = cause.loadout_choice
    if change is not None:
        parts.append(
            f"choice:{_choice_text(change.before)}>{_choice_text(change.after)}"
        )
    return "|".join(parts)


def _choice_text(choice: frozenset[tuple[CardKey, int]] | None) -> str:
    if choice is None:
        return "none"
    return ",".join(f"{key}x{count}" for key, count in sorted(choice))


@dataclass(frozen=True, slots=True)
class AppliedFix:
    """A stored fix that matched a break: ``rule`` as it was, then ``fix``."""

    rule: Rule
    card: CardKey
    fix: Fix


def _analysis(
    old: DeckInputs, new: DeckInputs, database: CardDatabase, today: dt.date
) -> tuple[ReviewAnalysis, BreakReport]:
    analysis = analyze(old, new, database, today=today)
    return analysis, find_breaks(old, new, analysis, database)


def _rewritten(inputs: DeckInputs, rule: Rule, fix: Fix) -> DeckInputs:
    if fix.rule is not None:
        rules = tuple(fix.rule if r.id == rule.id else r for r in inputs.rules)
        return replace(inputs, rules=rules)
    matchups = tuple(
        m.model_copy(update={"disabled_rule_ids": m.disabled_rule_ids - {rule.id}})
        for m in inputs.matchups
    )
    rules = tuple(r for r in inputs.rules if r.id != rule.id)
    return replace(inputs, rules=rules, matchups=matchups)


def with_fixes(
    old: DeckInputs,
    new: DeckInputs,
    database: CardDatabase,
    today: dt.date,
    fixes: tuple[StoredFix, ...],
) -> tuple[DeckInputs, DeckInputs, ReviewAnalysis, BreakReport, tuple[AppliedFix, ...]]:
    """Apply the stored fixes that still match a break, one at a time.

    After each fix both states get the rewritten rule and ``analyze`` and
    ``find_breaks`` run again (``changes/CLAUDE.md``), so the next break is the
    real one. Breaks are taken in report order; a stored fix matches by (rule
    id, card, fix kind, replacement) and is ignored without a match.
    """
    wanted = {(f.rule_id, f.card): f for f in fixes}
    done: set[tuple[str, CardKey]] = set()
    applied: list[AppliedFix] = []
    analysis, report = _analysis(old, new, database, today)
    while True:
        for found in report.breaks:
            key = (found.rule.id, found.card)
            if key in done or key not in wanted:
                continue
            done.add(key)
            fix = _matching_fix(found, wanted[key])
            if fix is None:
                continue
            old, new = (
                _rewritten(old, found.rule, fix),
                _rewritten(new, found.rule, fix),
            )
            applied.append(AppliedFix(found.rule, found.card, fix))
            analysis, report = _analysis(old, new, database, today)
            break
        else:
            return old, new, analysis, report, tuple(applied)


def _matching_fix(found: RuleBreak, stored: StoredFix) -> Fix | None:
    return next(
        (
            f
            for f in found.fixes
            if f.kind is stored.fix and f.card == stored.replacement
        ),
        None,
    )


@dataclass(frozen=True, slots=True)
class Review:
    """A pending review as the user sees it and apply writes it.

    ``old`` and ``new`` are the two states after the applied ``fixes``;
    ``analysis`` and ``report`` are computed on them. ``offered`` are the breaks
    of the unfixed states (what the fix choices come from), ``choices`` the
    stored choices that are still valid, ``preserved`` every Preserve result
    for them (``error`` set: that matchup stays in the review).
    """

    deck_id: int
    staged: StagedSync
    loadout_choice: LoadoutChoice | None
    old: DeckInputs
    new: DeckInputs
    analysis: ReviewAnalysis
    report: BreakReport
    offered: tuple[RuleBreak, ...]
    fixes: tuple[AppliedFix, ...]
    choices: Mapping[tuple[Cause, PlanKey], Choice]
    preserved: tuple[PreserveResult, ...]
    cards: CardDatabase
    today: dt.date
    modular_zones: ModularZones | None = None

    def choice_of(self, cause: Cause, plan: PlanKey) -> Choice:
        """Return what the review does with ``cause`` in the matchup ``plan``."""
        chosen = self.choices.get((cause, plan))
        if chosen is not None:
            return chosen
        offered = self.report.choices_for(cause, plan)
        return (
            cause.default_choice if cause.default_choice in offered else Choice.FOLLOW
        )


@dataclass(frozen=True, slots=True)
class Answers:
    """The user's answers of the sync review (as ``confirm_sync`` takes them).

    ``decklist`` is the corrected main/sideboard split, ``loadout_choice`` the
    default loadout choice, ``modular_zones`` the slots of modular equipment
    (``()`` clears them); ``None`` leaves each as staged.
    """

    decklist: DeckList | None = None
    loadout_choice: LoadoutChoice | None = None
    modular_zones: ModularZones | None = None


@dataclass(frozen=True, slots=True)
class Applied:
    """A sync that was written at once."""

    result: SyncResult


@dataclass(frozen=True, slots=True)
class Pending:
    """A sync stored as a pending review of ``deck_id``."""

    deck_id: int


def _inputs(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    final: DeckList,
    answers: Answers,
) -> tuple[DeckInputs, DeckInputs]:
    """Return the old (stored) and new (staged) inputs of an existing deck."""
    before = staged.before
    if before is None:
        msg = "A new deck has no old state"
        raise ValueError(msg)
    stored = load_inputs(session, before.deck_id, database)
    # Archived matchups (#33) are nobody's: not reviewed, not rewritten.
    old = replace(stored, matchups=tuple(m for m in stored.matchups if not m.archived))
    chosen = answers.loadout_choice
    if chosen is None:
        chosen = staged.kept_choice
    zones = answers.modular_zones
    new = replace(
        old,
        format=staged.format,
        decklist=final,
        loadout_choice=None if chosen is None else Counter(chosen),
        modular_zones=staged.kept_zones if zones is None else zones,
        left_out=(),
    )
    return old, new


def _valid_choices(
    analysis: ReviewAnalysis,
    report: BreakReport,
    stored: Mapping[tuple[PlanKey, str], Choice],
) -> dict[tuple[Cause, PlanKey], Choice]:
    found: dict[tuple[Cause, PlanKey], Choice] = {}
    for effect in analysis.causes:
        ref = cause_ref(effect.cause)
        for change in effect.matchups:
            plan = change.before.matchup.key
            chosen = stored.get((plan, ref))
            if chosen is not None and chosen in report.choices_for(effect.cause, plan):
                found[(effect.cause, plan)] = chosen
    return found


def open_review(
    session: Session, database: CardDatabase, deck_id: int, *, today: dt.date
) -> Review:
    """Open the deck's pending review; nothing is saved but a re-staged stage.

    Raises:
        NoPendingReviewError: the deck has no pending review.
        PendingUnreadableError: the stored stage can't be read or no longer fits.
        StaleSyncError: the deck changed since the stage (or was deleted).
        LoadoutPickNeededError: the stage's default loadout needs a pick.
        LoadoutChoiceNeededError: the stored deck's default loadout needs a choice.

    """
    deck = load_deck(session, deck_id, "deck")
    stage, staged = _load_stage(session, database, deck)
    if _pick_open(stage, staged):
        msg = f"Pick the default loadout on {deck.name}'s Deck tab first"
        raise LoadoutPickNeededError(msg)
    final = staged.decklist
    choice = None if stage.loadout_choice is None else dict(stage.loadout_choice)
    answers = Answers(loadout_choice=choice, modular_zones=stage.modular_zones)
    if stage.card_db_version != staged.card_db_version:
        restaged = _stage_of(staged, final, answers)
        pending.replace_stage(session, deck, restaged.model_dump_json())
    old, new = _inputs(session, database, staged, final, answers)
    offered = _analysis(old, new, database, today)[1].breaks
    old, new, analysis, report, fixes = with_fixes(
        old, new, database, today, pending.load_fixes(session, deck)
    )
    choices = _valid_choices(analysis, report, pending.load_choices(session, deck))
    preserved = preserve(
        PreserveInputs(old, new, analysis, report, database, today), choices
    )
    return Review(
        deck_id,
        staged,
        choice,
        old,
        new,
        analysis,
        report,
        offered,
        fixes,
        choices,
        preserved,
        database,
        today,
        stage.modular_zones,
    )


def choose(
    session: Session, review: Review, cause: Cause, plan: PlanKey, choice: Choice
) -> None:
    """Save the choice for ``cause`` in the matchup ``plan``; flush.

    Raises:
        ValueError: the cause doesn't list that matchup, or doesn't offer the choice.

    """
    listed = any(
        effect.cause == cause
        and any(c.before.matchup.key == plan for c in effect.matchups)
        for effect in review.analysis.causes
    )
    if not listed or choice not in review.report.choices_for(cause, plan):
        msg = f"{choice.value} is not offered for {cause_ref(cause)} against {plan}"
        raise ValueError(msg)
    deck = load_deck(session, review.deck_id, "deck")
    pending.set_choice(session, deck, plan, cause_ref(cause), choice)


def choose_fix(
    session: Session, review: Review, rule_id: str, card: CardKey, fix: Fix | None
) -> None:
    """Save ``fix`` for the break of ``rule_id`` on ``card`` (``None`` clears it).

    Raises:
        ValueError: no such break offers that fix.

    """
    deck = load_deck(session, review.deck_id, "deck")
    if fix is None:
        pending.clear_fix(session, deck, rule_id, card)
        return
    breaks = (*review.offered, *review.report.breaks)
    if not any(
        b.rule.id == rule_id and b.card == card and fix in b.fixes for b in breaks
    ):
        msg = f"No break of rule {rule_id} on {card} offers {fix.kind.value}"
        raise ValueError(msg)
    pending.set_fix(session, deck, StoredFix(rule_id, card, fix.kind, fix.card))


def discard_pending(session: Session, deck_id: int) -> None:
    """Delete the deck's pending review with its choices; flush."""
    pending.delete_pending(session, load_deck(session, deck_id, "deck"))


@dataclass(frozen=True, slots=True)
class Compared:
    """What an applied sync was compared with, for its log entry.

    ``review`` is set when the user's choices applied (else every cause is
    Followed); ``loadout_choice`` the explicit choice given, if any.
    """

    analysis: ReviewAnalysis
    report: BreakReport
    fixes: tuple[AppliedFix, ...] = ()
    review: Review | None = None
    loadout_choice: LoadoutChoice | None = None


def sync_entry(
    staged: StagedSync,
    final: DeckList,
    database: CardDatabase,
    compared: Compared | None,
    answers: Answers = Answers(),
) -> SyncEntry:
    """Return the change-log entry of an applied sync.

    ``final`` is the decklist written (the user's corrected split included): the
    logged changes are its diff against the last approved one. ``compared`` is
    ``None`` when no comparison ran (a new deck, a hero change).
    """
    changes = [
        *diff(staged.previous or DeckList(final.hero, database), final).human_summary(),
        *staged.deck_changes(),
    ]
    before, loadout_choice = staged.before, answers.loadout_choice
    if (
        before is not None
        and loadout_choice is not None
        and tuple(sorted(loadout_choice.items())) != before.loadout_choice
    ):
        changes.append("Default loadout choice changed")
    zones = answers.modular_zones
    if before is not None and zones is not None and zones != before.modular_zones:
        changes.append("Modular slots changed")
    matchups: dict[PlanKey, list[CauseEntry]] = {}
    fixes: tuple[AppliedFix, ...] = ()
    breaks: tuple[RuleBreak, ...] = ()
    if compared is not None:
        fixes, breaks = compared.fixes, compared.report.breaks
        review = compared.review
        for effect in compared.analysis.causes:
            for change in effect.matchups:
                plan = change.before.matchup.key
                chosen = (
                    Choice.FOLLOW
                    if review is None
                    else review.choice_of(effect.cause, plan)
                )
                matchups.setdefault(plan, []).append(
                    CauseEntry(cause=cause_ref(effect.cause), choice=chosen)
                )
    return SyncEntry(
        changes=tuple(changes),
        matchups=tuple(
            MatchupEntry(hero=p.hero, kind=p.kind, variant_name=p.name, causes=tuple(c))
            for p, c in matchups.items()
        ),
        fixes=tuple(
            FixEntry(
                rule=rule_label(a.rule),
                card=a.card,
                fix=a.fix.kind,
                replacement=a.fix.card,
            )
            for a in fixes
        ),
        open_breaks=tuple(
            BreakEntry(
                rule=rule_label(b.rule),
                card=b.card,
                kind=b.kind.value,
                asked=b.asked,
                available=b.available,
            )
            for b in breaks
        ),
    )


def _refuse_pending(session: Session, staged: StagedSync) -> None:
    """Raise ``ReviewPendingError`` when the target deck has a pending review."""
    if staged.before is None:
        return
    deck = load_deck(session, staged.before.deck_id, "deck")
    if pending.load_pending(session, deck) is not None:
        msg = f"{deck.name} already has a pending review: apply or discard it first"
        raise ReviewPendingError(msg)


def apply_now(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    answers: Answers = Answers(),
    *,
    today: dt.date,
) -> SyncResult:
    """Write the sync at once with every cause Followed, and log it.

    A new deck and a hero change are written without analysis (the old
    matchups belong to another plan). Otherwise the review's analysis gives the
    tags to save and the log's matchups and open breaks. Same errors as
    ``confirm_sync``; flush, never commit.
    """
    decklist, loadout_choice = answers.decklist, answers.loadout_choice
    final = validate_sync(
        session, database, staged, decklist=decklist, loadout_choice=loadout_choice
    )
    _refuse_pending(session, staged)
    analysis: ReviewAnalysis | None = None
    report: BreakReport | None = None
    if staged.before is not None and staged.hero_change is None:
        old, new = _inputs(session, database, staged, final, answers)
        try:
            analysis, report = _analysis(old, new, database, today)
        except LoadoutChoiceNeededError:
            analysis = report = None  # the stored deck needs a choice: no comparison
    result = confirm_sync(
        session, database, staged, decklist=decklist, loadout_choice=loadout_choice
    )
    save_modular_zones(session, result.deck_id, answers.modular_zones)
    deck = load_deck(session, result.deck_id, "deck")
    if analysis is not None:
        plans.save_tags(session, deck, analysis.tags)
    new_cards.record(session, database, staged, final, today=today)
    add_entry(
        session,
        deck,
        sync_entry(
            staged,
            final,
            database,
            None if analysis is None or report is None else Compared(analysis, report),
            answers,
        ),
    )
    return result


def submit_sync(
    session: Session,
    database: CardDatabase,
    staged: StagedSync,
    answers: Answers = Answers(),
    *,
    today: dt.date,
) -> Applied | Pending:
    """Save the sync: at once when no matchup's result changes, else as a pending review.

    Every check of ``confirm_sync`` runs first. Applied at once: a new deck, a
    hero change, a sync whose analysis reviews no matchup, and one of a stored
    deck that itself needs a loadout choice (nothing to compare). A sync that
    leaves a pick open, or changes a matchup, is stored instead (nothing of the
    deck changes) and ``Pending`` returned.

    Raises:
        ReviewPendingError: the deck already has a pending review.

    plus the errors of ``confirm_sync``. Flush, never commit.

    """
    decklist, loadout_choice = answers.decklist, answers.loadout_choice
    final = validate_sync(
        session, database, staged, decklist=decklist, loadout_choice=loadout_choice
    )
    before = staged.before
    if before is None or staged.hero_change is not None:
        return Applied(apply_now(session, database, staged, answers, today=today))
    deck = load_deck(session, before.deck_id, "deck")
    if pending.load_pending(session, deck) is not None:
        msg = f"{deck.name} already has a pending review: apply or discard it first"
        raise ReviewPendingError(msg)
    old, new = _inputs(session, database, staged, final, answers)
    if _needs_pick(database, new) and not _needs_pick(database, old):
        needs_review = True
    else:
        try:
            needs_review = analyze(old, new, database, today=today).needs_review
        except LoadoutChoiceNeededError:
            needs_review = False
    if not needs_review:
        return Applied(apply_now(session, database, staged, answers, today=today))
    stage = _stage_of(staged, final, answers)
    pending.save_pending(session, deck, stage.model_dump_json())
    return Pending(before.deck_id)
