"""The UI's session state: which screen is shown and the import flow's data.

Only plain data lives here (deck ids, parsed exports, the choice, the stage,
split edits, loadout picks), never ``Deck`` rows. Widget keys are listed too,
so callbacks can set them before the widgets are drawn. A state key must not
equal a widget key.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, cast

import streamlit as st

from fab_sideboard_companion.changes.matchup_import import StagedMatchupImport
from fab_sideboard_companion.changes.sync_stage import StagedChange, StagedSync
from fab_sideboard_companion.changes.sync_target import DeckChoice, SyncTarget
from fab_sideboard_companion.domain.enums import Format, PdfSplitMode, PitchDisplay
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.importers import ParsedExports
from fab_sideboard_companion.ui.models import ImportNotes, WornState
from fab_sideboard_companion.ui.rule_views import EditorState

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.hero_names import HeroNicknames
    from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
    from fab_sideboard_companion.engine.suggestion_plan import Preview
    from fab_sideboard_companion.engine.suggestions import Suggestion
    from fab_sideboard_companion.pdf.settings import PdfSettings
    from fab_sideboard_companion.ui.card_update_views import FetchOutcome
    from fab_sideboard_companion.ui.export_views import ExportResult
    from fab_sideboard_companion.ui.import_box import ImportItem
    from fab_sideboard_companion.ui.models import Counts


class Page(StrEnum):
    """Which screen the main area shows."""

    HOME = "home"
    """The open deck, or the empty states when none is open."""
    IMPORT = "import"
    CHOICE = "choice"
    REVIEW = "review"
    MATCHUP_IMPORT = "matchup_import"
    """The Fabrary matchup import screen of the open deck (#18)."""
    MATCHUP = "matchup"
    """The page of one matchup of the open deck (#20)."""
    PDF_EXPORT = "pdf_export"
    """The PDF export page of the open deck (#23)."""
    CHANGE_REVIEW = "change_review"
    """The pending change review of the open deck (#30)."""
    HERO_NICKNAMES = "hero_nicknames"
    """The app-wide "Hero nicknames" page (#96)."""
    SUGGESTION = "suggestion"
    """The preview of one rule suggestion of the open deck (#38)."""


class Flash(StrEnum):
    """How a one-render message is shown.

    A run that then reruns uses ``TOAST``: its own ``st.toast`` is lost in
    ``AppTest``.
    """

    SUCCESS = "success"
    INFO = "info"
    TOAST = "toast"
    ERROR = "error"
    FADING = "fading"
    """A toast shown for ``FADE_SECONDS``; its message is escaped Markdown."""


FADE_SECONDS = 10
"""How long a ``Flash.FADING`` toast stays (owner, #97)."""


@dataclass(frozen=True, slots=True)
class OpenSuggestion:
    """The suggestion on the preview page, with the new rule's id.

    ``plan`` names the matchup page it was opened from (``None``: the Rules tab).
    """

    suggestion: Suggestion
    rule_id: str
    plan: PlanKey | None = None


@dataclass(slots=True)
class CardUpdateRun:
    """A requested card data update; ``outcome`` is set once the fetch ended."""

    outcome: FetchOutcome | None = None


@dataclass(frozen=True, slots=True)
class GeneratedPdf:
    """The export page's made PDF, with the deck and settings it was made from."""

    result: ExportResult
    deck_id: int
    settings: PdfSettings
    pitch_warning: PitchWarningSettings
    nicknames: HeroNicknames


PAGE = "page"
OPEN_DECK = "open_deck"
DECK_RADIO = "deck_radio"
"""The sidebar radio's widget key: synced from ``OPEN_DECK`` before it is drawn."""
IMPORT_ITEMS = "import_items"
"""What the Import Deck page's box holds (``import_box.ImportItem``).

Not a flow key: it outlives a failed import and the way back from the review.
"""
IMPORT_BOX_ERROR = "import_box_error"
"""The messages of what the box refused last."""
IMPORT_ERROR = "import_error"
PARSED = "parsed"
CHOICE = "choice"
CHOICE_ERROR = "choice_error"
STAGED = "staged"
STAGE_ERROR = "stage_error"
REVIEW_ERROR = "review_error"
REVIEW_STALE = "review_stale"
SIDE_EDITS = "side_edits"
"""The sideboard copies of deck cards the user set, per card key."""
WORN = "worn"
"""The review's worn state (``models.WornState``); missing: derived from the split."""
FLASHES = "flashes"
DELETE_OPENED_AT = "delete_opened_at"
RENAMING = "renaming"
"""The id of the deck whose rename box is open, ``None`` for none."""
TAG_ERROR = "tag_error"
"""A refused tag edit's message, shown once under the card tags (Tags tab)."""
TAG_RENAMING = "tag_renaming"
"""The role tag whose rename form is open in the rankings, ``None`` for none."""
TAG_RENAME_ERROR = "tag_rename_error"
RULE_EDITOR = "rule_editor"
"""The open rule editor (``rule_views.EditorState``), ``None`` for the list."""
RULE_COUNTER = "rule_editor_count"
"""Counts editors opened: part of every ``redit_`` widget key."""
RULE_DELETE = "rule_delete"
"""The id of the rule whose delete dialog is open."""
RULE_WIDGET_PREFIX = "redit_"
OPEN_MATCHUP = "open_matchup"
"""The plan (``PlanKey``) of the open matchup page."""
MATCHUP_PAGE_PREFIX = "mu_"
MATCHUP_FILTER = "mlist_filter"
_IMPORT_PICKS = ("heroes", "plan", "name", "use", "target")
USE_HEROES = "heroes"
USE_TARGET = "target"
"""What the matchup import's "Use as" radio holds per asked name."""
TARGET_DIALOG = "target_dialog"
"""Set while the "new class/tag matchup" dialog is open (Matchups tab)."""
TARGET_WIDGET_PREFIX = "tgt_"
VARIANT_DIALOG = "variant_dialog"
"""The hero name whose "new plan" dialog is open (Matchups tab or matchup page)."""
VARIANT_WIDGET_PREFIX = "var_"
MATCHUP_DELETE = "mu_delete_open"
"""Set while the matchup page's delete dialog is open (a ``mu_`` key)."""
MATCHUP_ERROR_KEY = "mu_error"
"""A refused write of the matchup page, shown once."""
"""Prefix of the matchup page's widget keys (dropped with the page)."""
PDF_PAGE_PREFIX = "pdf_"
"""Prefix of the export page's widget and state keys (dropped with the page)."""
PDF_RESULT = "pdf_result"
"""The made PDF (``GeneratedPdf``), kept for this page visit only."""
PDF_ERROR = "pdf_error"
"""A refused export setting's message, shown once."""
PDF_STATS_ERROR = "pdf_stats_error"
"""A refused statistic list change's message, shown once."""
CHANGE_REVIEW_PREFIX = "cr_"
"""Prefix of the change review's widget and state keys (dropped with the page)."""
CHANGE_REVIEW_ERROR = "cr_error"
"""A refused review action's message, shown once."""
SUGGESTION_PREFIX = "sg_"
"""Prefix of the suggestion preview's widget and state keys (dropped with it)."""
SUGGESTION_OPENED = "sg_opened"
"""The previewed suggestion (``OpenSuggestion``)."""
SUGGESTION_SHOWN = "sg_shown"
"""The preview drawn last. Apply sends it, so a deck changed since is stale."""
SUGGESTION_NAME = "sg_shown_name"
"""The typed tag name of the preview drawn last."""
SUGGESTION_ERROR = "sg_error"
"""A refused apply's message, shown once."""
SUGGESTIONS_DISMISSED = "dismissed_suggestions"
"""Dismissed suggestions per deck id, for this session only (owner, #38)."""
SUGGESTION_OFFER = "suggestion_offer"
"""The id of the deck whose "rule suggestions found" box shows."""
SUGGESTIONS_EXPANDED = "suggestions_expanded"
"""Set by "Review suggestions": the Rules tab's list starts open."""
DECK_TABS = "deck_tabs"
"""The deck page's tabs widget key (set to open a tab)."""
CHANGE_REVIEW_DISCARD = "cr_discarding"
"""Set while the discard confirmation is shown."""
NICKNAME_PAGE_PREFIX = "nick_"
"""Prefix of the nicknames page's widget and state keys (dropped with the page)."""
NICKNAME_ERROR = "nick_error"
"""A refused nickname's message, shown once."""
NICKNAME_RETURN = "nick_return"
"""The ``Page`` that "Back" on the nicknames page returns to."""
OPP_RENAMING = "opp_renaming"
"""The opponent tag whose rename form is open, ``None`` for none."""
OPP_RENAME_ERROR = "opp_rename_error"
OPP_NEW_ERROR = "opp_new_error"
_TAG_KEYS = (
    TAG_ERROR,
    TAG_RENAMING,
    TAG_RENAME_ERROR,
    OPP_RENAMING,
    OPP_RENAME_ERROR,
    OPP_NEW_ERROR,
    "rank_tag",
    "rank_rename_input",
)
"""Tags-tab state that belongs to one deck: dropped when another deck opens."""
_TAG_PREFIXES = ("opp_new_", "opp_rnin_", "opp_heroes_", "tag_core_", "tag_roles_")
"""Prefixes of the Tags tab's per-card and per-tag widget keys (dropped with them)."""
CARD_UPDATE = "card_update"
"""The sidebar's "Update card data" button."""
CARD_UPDATE_RUN = "card_update_run"
"""The requested update (``CardUpdateRun``), gone once its result is handled."""
CARD_UPDATED = "card_updated"
"""The version a finished update installed, announced after the next start."""
CARD_UPDATE_DISMISS = "card_update_dismiss"
CARD_UPDATE_OPEN_PREFIX = "card_update_open_"
PITCH_DISPLAY = "pitch_display"
"""The app-wide pitch display setting, read from the database once per run."""
CHOSEN_TARGET = "chosen_target"
SPLIT_CHOICE = "split_choice"
"""The PDF split mode picked in the review (a ``PdfSplitMode``); saved only on confirm."""

DECK_EDIT = "deck_edit_stage"
"""The stage the Deck tab's editor drew last (a ``StagedChange``)."""
DECK_EDIT_MODE = "deck_edit_mode"
"""Whether that stage edits the saved deck or a pending open loadout pick."""
DECK_EDIT_ERROR = "deck_edit_error"
IMPORT_NOTES = "import_notes"
"""The ``ImportNotes`` of a newly created deck, until dismissed or another opens."""

FORMAT_STEP = "format_step"
"""Set when the target page asks only for a new deck's format (nothing to sync into)."""
FORMAT_CHOICE = "format_choice"
"""The ``Format`` picked on the target page for a new deck whose format is open."""
COPY_CHOICE = "copy_choice"
"""The id of the saved deck the new deck copies its plan from (kept for re-stages)."""

MATCHUP_OFFER = "matchup_offer"
"""``(deck_id, ParsedExports)``: the new deck's PDF matchups offered for import."""
MATCHUP_STAGE = "matchup_stage"
"""The staged matchup import (``StagedMatchupImport``)."""
MATCHUP_PARSED = "matchup_parsed"
"""The parsed exports the matchup import was staged from (to stage again)."""
MATCHUP_STAGE_COUNT = "matchup_stage_count"
"""Counts stages: part of every ``mi_*`` widget key, so a new stage starts fresh."""
MATCHUP_PICKS = "matchup_picks"
"""Equipment picks per matchup index: ``{index: {subject: CardKey}}``."""
MATCHUP_ERROR = "matchup_error"
"""``(reason, problems)`` of a matchup import that could not be staged."""
MATCHUP_STALE = "matchup_stale"
MATCHUP_CONFIRM_ERROR = "matchup_confirm_error"
MATCHUP_UPLOAD_VERSION = "matchup_upload_version"
MATCHUP_WIDGET_PREFIX = "mi_"

CHOICE_ANSWER = "choice_answer"
"""The target page's radio (new deck or sync)."""
CHOICE_DECK = "choice_deck"
"""The target page's deck selectbox."""
CHOICE_FORMAT = "choice_format"
"""The target page's "Format" selectbox."""
CHOICE_COPY = "choice_copy"
"""The target page's "Copy plan from" selectbox."""
_CHOICE_WIDGETS = (CHOICE_ANSWER, CHOICE_DECK, CHOICE_FORMAT, CHOICE_COPY)

_MATCHUP_KEYS = (
    MATCHUP_STAGE,
    MATCHUP_PARSED,
    MATCHUP_PICKS,
    MATCHUP_STALE,
    MATCHUP_CONFIRM_ERROR,
    MATCHUP_ERROR,
)
"""The matchup import's keys. Not flow keys: the offer and the stage must
outlive ``drop_flow`` (it runs when the deck that offers them is created)."""

_FLOW_KEYS = (
    IMPORT_ERROR,
    PARSED,
    CHOICE,
    CHOICE_ERROR,
    STAGED,
    STAGE_ERROR,
    REVIEW_ERROR,
    REVIEW_STALE,
    SIDE_EDITS,
    WORN,
    DECK_EDIT,
    DECK_EDIT_MODE,
    DECK_EDIT_ERROR,
    CHOSEN_TARGET,
    SPLIT_CHOICE,
    FORMAT_STEP,
    FORMAT_CHOICE,
    COPY_CHOICE,
    *_CHOICE_WIDGETS,
)


def get(key: str, default: object = None) -> object:
    """Return a session value (``default`` when unset)."""
    return st.session_state.get(key, default)


def _typed[T](key: str, kind: type[T]) -> T | None:
    value = st.session_state.get(key)
    return value if isinstance(value, kind) else None


def put(key: str, value: object) -> None:
    """Set a session value."""
    st.session_state[key] = value


def page() -> Page:
    """Return the current screen."""
    return Page(str(get(PAGE, Page.HOME)))


def go(target: Page) -> None:
    """Switch the main area to ``target`` (on the next draw)."""
    put(PAGE, target)


def import_items() -> tuple[ImportItem, ...]:
    """Return what the Import Deck page's box holds."""
    value = get(IMPORT_ITEMS)
    return cast("tuple[ImportItem, ...]", value) if isinstance(value, tuple) else ()


def import_problems() -> tuple[str, ...]:
    """Return the messages of what the box refused last."""
    value = get(IMPORT_BOX_ERROR)
    return cast("tuple[str, ...]", value) if isinstance(value, tuple) else ()


def drop_import_box() -> None:
    """Empty the Import Deck page's box (it holds the exports as given)."""
    st.session_state.pop(IMPORT_ITEMS, None)
    st.session_state.pop(IMPORT_BOX_ERROR, None)


def open_deck_id() -> int | None:
    """Return the open deck's id, or ``None``."""
    return _typed(OPEN_DECK, int)


def open_deck(deck_id: int | None) -> None:
    """Open ``deck_id`` (``None``: no deck open) and show it."""
    put(OPEN_DECK, deck_id)
    drop_deck_edit()
    notes = import_notes()
    if notes is not None and notes.deck_id != deck_id:
        drop_import_notes()
    put(RENAMING, None)
    drop_import_box()
    for key in _TAG_KEYS:
        st.session_state.pop(key, None)
    drop_rule_editor()
    drop_matchup_page()
    drop_pdf_page()
    drop_change_review_page()
    drop_nickname_page()
    drop_suggestion_page()
    st.session_state.pop(SUGGESTION_OFFER, None)
    st.session_state.pop(SUGGESTIONS_EXPANDED, None)
    for key in [k for k in st.session_state if str(k).startswith(_TAG_PREFIXES)]:
        st.session_state.pop(key, None)
    go(Page.HOME)


def switch_deck(deck_id: int | None) -> None:
    """Open ``deck_id`` from outside its pages: drop the flow and matchup import."""
    drop_flow()
    drop_matchup_offer()
    drop_matchup_import()
    open_deck(deck_id)


def request_card_update() -> None:
    """Ask for a card data update; the main area runs it."""
    put(CARD_UPDATE_RUN, CardUpdateRun())


def card_update_run() -> CardUpdateRun | None:
    """Return the requested card data update, if any."""
    return _typed(CARD_UPDATE_RUN, CardUpdateRun)


def drop_card_update_run() -> None:
    """Forget the update: the button works again."""
    st.session_state.pop(CARD_UPDATE_RUN, None)


def take_card_updated() -> str | None:
    """Return and clear the version a finished update installed."""
    version = st.session_state.pop(CARD_UPDATED, None)
    return version if isinstance(version, str) else None


def open_matchup_plan() -> PlanKey | None:
    """Return the plan of the open matchup page, or ``None``."""
    return _typed(OPEN_MATCHUP, PlanKey)


def drop_matchup_page() -> None:
    """Forget the open matchup, its hero-rule editor and every ``mu_`` widget."""
    st.session_state.pop(OPEN_MATCHUP, None)
    close_variant()
    close_target()
    editor = _typed(RULE_EDITOR, EditorState)
    if editor is not None and editor.hero is not None:
        drop_rule_editor()
    st.session_state.pop(RULE_DELETE, None)
    for key in [k for k in st.session_state if str(k).startswith(MATCHUP_PAGE_PREFIX)]:
        st.session_state.pop(key, None)


def open_target() -> None:
    """Open the "new class/tag matchup" dialog (a fresh dialog state)."""
    close_target()
    close_variant()
    put(TARGET_DIALOG, "open")


def close_target() -> None:
    """Forget the "new class/tag matchup" dialog and every ``tgt_`` widget."""
    st.session_state.pop(TARGET_DIALOG, None)
    prefix = TARGET_WIDGET_PREFIX
    for key in [k for k in st.session_state if str(k).startswith(prefix)]:
        st.session_state.pop(key, None)


def target_dialog_open() -> bool:
    """Whether the "new class/tag matchup" dialog is open."""
    return _typed(TARGET_DIALOG, str) is not None


def open_variant(hero: str) -> None:
    """Open the "new plan" dialog against ``hero`` (a fresh dialog state)."""
    close_variant()
    close_target()
    put(VARIANT_DIALOG, hero)


def close_variant() -> None:
    """Forget the "new plan" dialog: its hero and every ``var_`` widget."""
    st.session_state.pop(VARIANT_DIALOG, None)
    prefix = VARIANT_WIDGET_PREFIX
    for key in [k for k in st.session_state if str(k).startswith(prefix)]:
        st.session_state.pop(key, None)


def variant_hero() -> str | None:
    """Return the hero of the open "new plan" dialog."""
    return _typed(VARIANT_DIALOG, str)


def open_matchup(plan: PlanKey) -> None:
    """Show the page of the matchup ``plan`` (a fresh page state)."""
    drop_matchup_page()
    drop_pdf_page()
    drop_change_review_page()
    drop_deck_edit()
    put(OPEN_MATCHUP, plan)
    go(Page.MATCHUP)


def drop_pdf_page() -> None:
    """Forget the export page: every ``pdf_`` widget and the made PDF."""
    for key in [k for k in st.session_state if str(k).startswith(PDF_PAGE_PREFIX)]:
        st.session_state.pop(key, None)


def open_export() -> None:
    """Show the PDF export page of the open deck (a fresh page state)."""
    drop_pdf_page()
    drop_change_review_page()
    drop_deck_edit()
    go(Page.PDF_EXPORT)


def drop_change_review_page() -> None:
    """Forget the change review page: every ``cr_`` key."""
    for key in [k for k in st.session_state if str(k).startswith(CHANGE_REVIEW_PREFIX)]:
        st.session_state.pop(key, None)


def open_change_review() -> None:
    """Show the pending change review of the open deck (a fresh page state)."""
    drop_change_review_page()
    drop_deck_edit()
    go(Page.CHANGE_REVIEW)


def drop_nickname_page() -> None:
    """Forget the nicknames page: every ``nick_`` key."""
    for key in [k for k in st.session_state if str(k).startswith(NICKNAME_PAGE_PREFIX)]:
        st.session_state.pop(key, None)


def open_nicknames() -> None:
    """Show the nicknames page, remembering the page "Back" returns to."""
    current = page()
    if current is not Page.HERO_NICKNAMES:
        drop_nickname_page()
        put(NICKNAME_RETURN, current)
        drop_deck_edit()
    go(Page.HERO_NICKNAMES)


def close_nicknames() -> None:
    """Leave the nicknames page for the one it was opened from."""
    target = Page(str(get(NICKNAME_RETURN, Page.HOME)))
    drop_nickname_page()
    go(target)


def keep_import_widgets() -> None:
    """Keep the import flows' typed values while their page is not drawn.

    Streamlit forgets the state of a widget a run doesn't draw; writing a value
    back keeps it. These are the target page's picks and the matchup import's hero
    and plan picks, which are stored nowhere else.
    """
    picked = tuple(f"{MATCHUP_WIDGET_PREFIX}{name}_" for name in _IMPORT_PICKS)
    kept = _CHOICE_WIDGETS
    for key in list(st.session_state):
        if str(key) in kept or str(key).startswith(picked):
            st.session_state[key] = st.session_state[key]


def drop_choice_widgets() -> None:
    """Forget the target page's picks: it starts from the preselection again."""
    for key in _CHOICE_WIDGETS:
        st.session_state.pop(key, None)


def generated_pdf() -> GeneratedPdf | None:
    """Return the PDF made on this visit of the export page."""
    return _typed(PDF_RESULT, GeneratedPdf)


def rule_editor() -> EditorState | None:
    """Return the open rule editor, or ``None``."""
    return _typed(RULE_EDITOR, EditorState)


def drop_rule_editor() -> None:
    """Close the rule editor and its delete dialog; forget every ``redit_`` widget."""
    st.session_state.pop(RULE_EDITOR, None)
    st.session_state.pop(RULE_DELETE, None)
    for key in [k for k in st.session_state if str(k).startswith(RULE_WIDGET_PREFIX)]:
        st.session_state.pop(key, None)


def drop_flow() -> None:
    """Forget the import flow: parsed exports, choice, stage, edits, picks."""
    for key in _FLOW_KEYS:
        st.session_state.pop(key, None)
    drop_rule_editor()
    drop_matchup_page()
    drop_pdf_page()
    drop_change_review_page()
    drop_nickname_page()
    drop_suggestion_page()


def drop_suggestion_page() -> None:
    """Forget the suggestion preview: every ``sg_`` key."""
    for key in [k for k in st.session_state if str(k).startswith(SUGGESTION_PREFIX)]:
        st.session_state.pop(key, None)


def open_suggestion(
    suggestion: Suggestion, rule_id: str, plan: PlanKey | None = None
) -> None:
    """Show the preview page of ``suggestion`` (a fresh page state)."""
    drop_suggestion_page()
    drop_deck_edit()
    put(SUGGESTION_OPENED, OpenSuggestion(suggestion, rule_id, plan))
    go(Page.SUGGESTION)


def opened_suggestion() -> OpenSuggestion | None:
    """Return the previewed suggestion."""
    return _typed(SUGGESTION_OPENED, OpenSuggestion)


def shown_preview() -> Preview | None:
    """Return the preview drawn last."""
    found = get(SUGGESTION_SHOWN)
    return found if found is None else cast("Preview", found)


def dismissed_suggestions(deck_id: int) -> frozenset[Suggestion]:
    """Return the deck's suggestions dismissed in this session."""
    found = _typed(SUGGESTIONS_DISMISSED, dict) or {}
    return frozenset(found.get(deck_id, ()))


def dismiss_suggestion(deck_id: int, suggestion: Suggestion) -> None:
    """Hide ``suggestion`` for this session (a changed pattern shows again)."""
    found = dict(_typed(SUGGESTIONS_DISMISSED, dict) or {})
    found[deck_id] = dismissed_suggestions(deck_id) | {suggestion}
    put(SUGGESTIONS_DISMISSED, found)


def review_suggestions() -> None:
    """Open the Rules tab with its suggestions expanded; drop the offer."""
    st.session_state.pop(SUGGESTION_OFFER, None)
    st.session_state[SUGGESTIONS_EXPANDED] = True
    st.session_state[DECK_TABS] = "Rules"


def matchup_offer(deck_id: int) -> ParsedExports | None:
    """Return the parsed exports offered for ``deck_id``'s matchup import."""
    offer = get(MATCHUP_OFFER)
    if isinstance(offer, tuple) and offer[0] == deck_id:
        found = offer[1]
        return found if isinstance(found, ParsedExports) else None
    return None


def drop_matchup_offer() -> None:
    """Forget the offer (Not now, another deck, a new import, delete)."""
    st.session_state.pop(MATCHUP_OFFER, None)


def matchup_stage() -> StagedMatchupImport | None:
    """Return the staged matchup import."""
    return _typed(MATCHUP_STAGE, StagedMatchupImport)


def matchup_key(*parts: object) -> str:
    """Return an ``mi_`` widget key of the current stage."""
    count = get(MATCHUP_STAGE_COUNT, 0)
    return "_".join(
        [f"{MATCHUP_WIDGET_PREFIX}{parts[0]}", str(count), *map(str, parts[1:])]
    )


def matchup_picks() -> dict[int, dict[str, CardKey]]:
    """Return the equipment picks of the staged matchup import (editable)."""
    picks = _typed(MATCHUP_PICKS, dict)
    if picks is None:
        picks = {}
        put(MATCHUP_PICKS, picks)
    return picks


def drop_matchup_import() -> None:
    """Forget the matchup import: the stage, picks and every ``mi_*`` widget."""
    for key in _MATCHUP_KEYS:
        st.session_state.pop(key, None)
    for key in [
        k for k in st.session_state if str(k).startswith(MATCHUP_WIDGET_PREFIX)
    ]:
        st.session_state.pop(key, None)


def flash(kind: Flash, message: str) -> None:
    """Show ``message`` once on the next draw."""
    put(FLASHES, [*take_flashes(), (kind, message)])


def take_flashes() -> list[tuple[Flash, str]]:
    """Return and clear the pending one-render messages."""
    found = st.session_state.pop(FLASHES, [])
    return [item for item in found if isinstance(item, tuple)]


def parsed() -> ParsedExports | None:
    """Return the parsed exports of the import in progress."""
    return _typed(PARSED, ParsedExports)


def choice() -> DeckChoice | None:
    """Return the target choice the user is asked."""
    return _typed(CHOICE, DeckChoice)


def staged() -> StagedSync | None:
    """Return the staged sync under review."""
    return _typed(STAGED, StagedSync)


def side_edits() -> Counts:
    """Return the split editor's sideboard copies per deck card (edited ones)."""
    edits = _typed(SIDE_EDITS, dict)
    if edits is None:
        edits = {}
        put(SIDE_EDITS, edits)
    return edits


def worn() -> WornState | None:
    """Return the review's edited worn state (``None``: not edited yet)."""
    return _typed(WORN, WornState)


def drop_worn() -> None:
    """Forget the worn state: the loadout section starts from the split again."""
    st.session_state.pop(WORN, None)


def deck_edit() -> StagedChange | None:
    """Return the deck page's edit in progress."""
    return _typed(DECK_EDIT, StagedChange)


def drop_deck_edit() -> None:
    """Forget the deck page's edit or loadout pick: stage, moves and worn state."""
    for key in (DECK_EDIT_MODE, DECK_EDIT_ERROR, REVIEW_ERROR):
        st.session_state.pop(key, None)
    drop_edit_changes()


def drop_edit_changes() -> None:
    """Forget the editor's stage, moves and worn state, keeping its messages."""
    for key in (DECK_EDIT, SIDE_EDITS, WORN):
        st.session_state.pop(key, None)


def import_notes() -> ImportNotes | None:
    """Return the "About this import" box of the last created deck."""
    return _typed(IMPORT_NOTES, ImportNotes)


def drop_import_notes() -> None:
    """Forget the "About this import" box."""
    st.session_state.pop(IMPORT_NOTES, None)


def dots_on() -> bool:
    """Return whether pitch shows as colored dots (this run's, not the DB's)."""
    return get(PITCH_DISPLAY) is PitchDisplay.DOTS


def keep_target(target: SyncTarget) -> None:
    """Remember the target of the last stage (for "Stage again")."""
    put(CHOSEN_TARGET, target)


def chosen_target() -> SyncTarget | None:
    """Return the target of the last stage."""
    return _typed(CHOSEN_TARGET, SyncTarget)


def split_choice() -> PdfSplitMode | None:
    """Return the review's chosen PDF split mode, or ``None`` (the deck's own)."""
    return _typed(SPLIT_CHOICE, PdfSplitMode)


def format_step() -> bool:
    """Return whether the target page only asks for the new deck's format."""
    return get(FORMAT_STEP) is True


def format_choice() -> Format | None:
    """Return the picked format of the new deck, or ``None``."""
    return _typed(FORMAT_CHOICE, Format)


def copy_choice() -> int | None:
    """Return the deck the new deck copies its plan from, or ``None``."""
    return _typed(COPY_CHOICE, int)


def text(key: str) -> str | None:
    """Return a string session value, or ``None``."""
    return _typed(key, str)
