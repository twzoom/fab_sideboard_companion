"""The only door from the screens to the library: thin calls, one session each.

The database is upgraded once per file and process (``open_library``, held
by ``st.cache_resource``); the card database is held the same way and
the engine comes from ``get_engine``, which already keeps one per file
(``library``). Every call opens its own session and closes it
before returning; writers commit, and any error rolls back. Screens keep deck
ids and the library's plain data (``ParsedExports``, ``DeckChoice``,
``StagedSync``) across reruns, never ``Deck`` rows.

Errors are the library's: ``ImportFailedError``, ``SyncError`` /
``StaleSyncError``, ``DeckNotFoundError``, ``DatabaseUpgradeError`` (incl.
``UnversionedDatabaseError``), ``DatabaseTooNewError`` and the card data
errors in ``CARD_DATA_ERRORS``; the PDF export adds ``PdfUnavailableError``.
"""

import sys
import types

from fab_sideboard_companion.ui.import_box import (
    MAX_UPLOAD_BYTES as MAX_UPLOAD_BYTES,
)
from fab_sideboard_companion.ui.services.core import (
    CARD_DATA_ERRORS as CARD_DATA_ERRORS,
)
from fab_sideboard_companion.ui.services.core import (
    PDF_UNAVAILABLE_MESSAGE as PDF_UNAVAILABLE_MESSAGE,
)
from fab_sideboard_companion.ui.services.core import (
    TEST_DB_PREFIX as TEST_DB_PREFIX,
)
from fab_sideboard_companion.ui.services.core import (
    Library as Library,
)
from fab_sideboard_companion.ui.services.core import (
    PdfUnavailableError as PdfUnavailableError,
)
from fab_sideboard_companion.ui.services.core import (
    _announced as _announced,
)
from fab_sideboard_companion.ui.services.core import (
    _card_database as _card_database,
)
from fab_sideboard_companion.ui.services.core import (
    _upgraded as _upgraded,
)
from fab_sideboard_companion.ui.services.core import (
    app_options as app_options,
)
from fab_sideboard_companion.ui.services.core import (
    apply_card_data as apply_card_data,
)
from fab_sideboard_companion.ui.services.core import (
    card_data_version as card_data_version,
)
from fab_sideboard_companion.ui.services.core import (
    db_path as db_path,
)
from fab_sideboard_companion.ui.services.core import (
    decks_need_card_data as decks_need_card_data,
)
from fab_sideboard_companion.ui.services.core import (
    dismiss_card_update as dismiss_card_update,
)
from fab_sideboard_companion.ui.services.core import (
    hero_nicknames as hero_nicknames,
)
from fab_sideboard_companion.ui.services.core import (
    installed_version as installed_version,
)
from fab_sideboard_companion.ui.services.core import (
    library as library,
)
from fab_sideboard_companion.ui.services.core import (
    load_old_card_data as load_old_card_data,
)
from fab_sideboard_companion.ui.services.core import (
    nicknames_view as nicknames_view,
)
from fab_sideboard_companion.ui.services.core import (
    open_library as open_library,
)
from fab_sideboard_companion.ui.services.core import (
    pdf_settings as pdf_settings,
)
from fab_sideboard_companion.ui.services.core import (
    pending_card_update as pending_card_update,
)
from fab_sideboard_companion.ui.services.core import (
    pitch_display as pitch_display,
)
from fab_sideboard_companion.ui.services.core import (
    pitch_warning as pitch_warning,
)
from fab_sideboard_companion.ui.services.core import (
    print_needs_attention as print_needs_attention,
)
from fab_sideboard_companion.ui.services.core import (
    remove_hero_nickname as remove_hero_nickname,
)
from fab_sideboard_companion.ui.services.core import (
    reset_pdf_settings as reset_pdf_settings,
)
from fab_sideboard_companion.ui.services.core import (
    run_fetch as run_fetch,
)
from fab_sideboard_companion.ui.services.core import (
    save_pdf_settings as save_pdf_settings,
)
from fab_sideboard_companion.ui.services.core import (
    set_hero_nickname as set_hero_nickname,
)
from fab_sideboard_companion.ui.services.core import (
    set_pitch_display as set_pitch_display,
)
from fab_sideboard_companion.ui.services.core import (
    set_pitch_warning as set_pitch_warning,
)
from fab_sideboard_companion.ui.services.core import (
    set_print_needs_attention as set_print_needs_attention,
)
from fab_sideboard_companion.ui.services.core import (
    set_show_unreleased as set_show_unreleased,
)
from fab_sideboard_companion.ui.services.core import (
    show_unreleased as show_unreleased,
)
from fab_sideboard_companion.ui.services.core import (
    take_quiet_card_update as take_quiet_card_update,
)
from fab_sideboard_companion.ui.services.core import (
    test_db_path as test_db_path,
)
from fab_sideboard_companion.ui.services.core import (
    today as today,
)
from fab_sideboard_companion.ui.services.core import (
    update_card_data as update_card_data,
)
from fab_sideboard_companion.ui.services.core import (
    upgrade_database as upgrade_database,
)
from fab_sideboard_companion.ui.services.core import (
    upgrade_notice as upgrade_notice,
)
from fab_sideboard_companion.ui.services.decks import deck_flags as deck_flags
from fab_sideboard_companion.ui.services.decks import (
    deck_view as deck_view,
)
from fab_sideboard_companion.ui.services.decks import (
    delete_deck as delete_deck,
)
from fab_sideboard_companion.ui.services.decks import (
    list_decks as list_decks,
)
from fab_sideboard_companion.ui.services.decks import (
    option_label as option_label,
)
from fab_sideboard_companion.ui.services.decks import (
    rename_deck as rename_deck,
)
from fab_sideboard_companion.ui.services.decks import (
    set_pdf_split_mode as set_pdf_split_mode,
)
from fab_sideboard_companion.ui.services.importing import (
    confirm_matchup_import as confirm_matchup_import,
)
from fab_sideboard_companion.ui.services.importing import (
    confirm_sync as confirm_sync,
)
from fab_sideboard_companion.ui.services.importing import (
    copy_sources as copy_sources,
)
from fab_sideboard_companion.ui.services.importing import (
    deck_format as deck_format,
)
from fab_sideboard_companion.ui.services.importing import (
    deck_name as deck_name,
)
from fab_sideboard_companion.ui.services.importing import (
    matchup_import_view as matchup_import_view,
)
from fab_sideboard_companion.ui.services.importing import (
    parse_inputs as parse_inputs,
)
from fab_sideboard_companion.ui.services.importing import (
    parse_items as parse_items,
)
from fab_sideboard_companion.ui.services.importing import (
    parsed_summary as parsed_summary,
)
from fab_sideboard_companion.ui.services.importing import (
    pick_target as pick_target,
)
from fab_sideboard_companion.ui.services.importing import (
    stage_matchup_import as stage_matchup_import,
)
from fab_sideboard_companion.ui.services.importing import (
    stage_sync as stage_sync,
)
from fab_sideboard_companion.ui.services.importing import (
    too_big as too_big,
)
from fab_sideboard_companion.ui.services.matchups import (
    MatchupDeleteImpact as MatchupDeleteImpact,
)
from fab_sideboard_companion.ui.services.matchups import (
    acknowledge as acknowledge,
)
from fab_sideboard_companion.ui.services.matchups import (
    acknowledge_pair as acknowledge_pair,
)
from fab_sideboard_companion.ui.services.matchups import (
    create_matchup as create_matchup,
)
from fab_sideboard_companion.ui.services.matchups import (
    create_selected as create_selected,
)
from fab_sideboard_companion.ui.services.matchups import (
    create_target as create_target,
)
from fab_sideboard_companion.ui.services.matchups import (
    create_variant as create_variant,
)
from fab_sideboard_companion.ui.services.matchups import (
    delete_matchup as delete_matchup,
)
from fab_sideboard_companion.ui.services.matchups import (
    dismiss_matchup_notices as dismiss_matchup_notices,
)
from fab_sideboard_companion.ui.services.matchups import (
    matchup_delete_impact as matchup_delete_impact,
)
from fab_sideboard_companion.ui.services.matchups import (
    matchup_page as matchup_page,
)
from fab_sideboard_companion.ui.services.matchups import (
    matchup_rules as matchup_rules,
)
from fab_sideboard_companion.ui.services.matchups import (
    matchups_tab as matchups_tab,
)
from fab_sideboard_companion.ui.services.matchups import (
    rename_variant as rename_variant,
)
from fab_sideboard_companion.ui.services.matchups import (
    set_fat_deck as set_fat_deck,
)
from fab_sideboard_companion.ui.services.matchups import (
    set_matchup_turn_order as set_matchup_turn_order,
)
from fab_sideboard_companion.ui.services.matchups import (
    set_note as set_note,
)
from fab_sideboard_companion.ui.services.matchups import (
    set_rule_enabled as set_rule_enabled,
)
from fab_sideboard_companion.ui.services.matchups import (
    set_turn_order_default as set_turn_order_default,
)
from fab_sideboard_companion.ui.services.matchups import (
    skip_suggestion as skip_suggestion,
)
from fab_sideboard_companion.ui.services.matchups import (
    target_options as target_options,
)
from fab_sideboard_companion.ui.services.matchups import (
    variant_options as variant_options,
)
from fab_sideboard_companion.ui.services.matchups import (
    withdraw_acknowledgment as withdraw_acknowledgment,
)
from fab_sideboard_companion.ui.services.matchups import (
    withdraw_pair as withdraw_pair,
)
from fab_sideboard_companion.ui.services.new_cards import (
    dismiss_new_card as dismiss_new_card,
)
from fab_sideboard_companion.ui.services.new_cards import (
    dismiss_new_card_for_matchup as dismiss_new_card_for_matchup,
)
from fab_sideboard_companion.ui.services.new_cards import (
    new_card_suggestions as new_card_suggestions,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    add_stat_tag as add_stat_tag,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    export_pdf as export_pdf,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    export_view as export_view,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    fit_pdf as fit_pdf,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    load_weasyprint as load_weasyprint,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    move_stat_tag as move_stat_tag,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    remove_stat_tag as remove_stat_tag,
)
from fab_sideboard_companion.ui.services.pdf_export import (
    stats_view as stats_view,
)
from fab_sideboard_companion.ui.services.review_flow import (
    answer_pick as answer_pick,
)
from fab_sideboard_companion.ui.services.review_flow import (
    apply_review as apply_review,
)
from fab_sideboard_companion.ui.services.review_flow import (
    choose_all as choose_all,
)
from fab_sideboard_companion.ui.services.review_flow import (
    choose_fix as choose_fix,
)
from fab_sideboard_companion.ui.services.review_flow import (
    choose_matchup as choose_matchup,
)
from fab_sideboard_companion.ui.services.review_flow import (
    count_line as count_line,
)
from fab_sideboard_companion.ui.services.review_flow import (
    deck_counts as deck_counts,
)
from fab_sideboard_companion.ui.services.review_flow import (
    describe_loadout as describe_loadout,
)
from fab_sideboard_companion.ui.services.review_flow import (
    discard_review as discard_review,
)
from fab_sideboard_companion.ui.services.review_flow import (
    equipment_view as equipment_view,
)
from fab_sideboard_companion.ui.services.review_flow import (
    export_diff as export_diff,
)
from fab_sideboard_companion.ui.services.review_flow import (
    format_name as format_name,
)
from fab_sideboard_companion.ui.services.review_flow import (
    import_notes as import_notes,
)
from fab_sideboard_companion.ui.services.review_flow import (
    initial_worn as initial_worn,
)
from fab_sideboard_companion.ui.services.review_flow import (
    leave_empty as leave_empty,
)
from fab_sideboard_companion.ui.services.review_flow import (
    loadout_answer as loadout_answer,
)
from fab_sideboard_companion.ui.services.review_flow import (
    option_caption as option_caption,
)
from fab_sideboard_companion.ui.services.review_flow import (
    pending_pick as pending_pick,
)
from fab_sideboard_companion.ui.services.review_flow import (
    review_diff as review_diff,
)
from fab_sideboard_companion.ui.services.review_flow import (
    review_view as review_view,
)
from fab_sideboard_companion.ui.services.review_flow import (
    same_worn as same_worn,
)
from fab_sideboard_companion.ui.services.review_flow import (
    save_edit as save_edit,
)
from fab_sideboard_companion.ui.services.review_flow import (
    split_counts as split_counts,
)
from fab_sideboard_companion.ui.services.review_flow import (
    split_differences as split_differences,
)
from fab_sideboard_companion.ui.services.review_flow import (
    split_rows as split_rows,
)
from fab_sideboard_companion.ui.services.review_flow import (
    stage_edit as stage_edit,
)
from fab_sideboard_companion.ui.services.review_flow import (
    toggle as toggle,
)
from fab_sideboard_companion.ui.services.review_flow import (
    unanswered as unanswered,
)
from fab_sideboard_companion.ui.services.review_flow import (
    with_side_edits as with_side_edits,
)
from fab_sideboard_companion.ui.services.rules import (
    DeleteImpact as DeleteImpact,
)
from fab_sideboard_companion.ui.services.rules import (
    delete_rule as delete_rule,
)
from fab_sideboard_companion.ui.services.rules import (
    editor_options as editor_options,
)
from fab_sideboard_companion.ui.services.rules import (
    get_rule as get_rule,
)
from fab_sideboard_companion.ui.services.rules import (
    matched_heroes as matched_heroes,
)
from fab_sideboard_companion.ui.services.rules import (
    matched_targets as matched_targets,
)
from fab_sideboard_companion.ui.services.rules import (
    move_rule as move_rule,
)
from fab_sideboard_companion.ui.services.rules import (
    rule_delete_impact as rule_delete_impact,
)
from fab_sideboard_companion.ui.services.rules import (
    rules_tab as rules_tab,
)
from fab_sideboard_companion.ui.services.rules import (
    save_rule as save_rule,
)
from fab_sideboard_companion.ui.services.suggestions import (
    apply_suggestion as apply_suggestion,
)
from fab_sideboard_companion.ui.services.suggestions import (
    preview_suggestion as preview_suggestion,
)
from fab_sideboard_companion.ui.services.suggestions import (
    suggestion_heading as suggestion_heading,
)
from fab_sideboard_companion.ui.services.suggestions import (
    suggestions as suggestions,
)
from fab_sideboard_companion.ui.services.tags import (
    add_opponent_tag as add_opponent_tag,
)
from fab_sideboard_companion.ui.services.tags import (
    move_ranked as move_ranked,
)
from fab_sideboard_companion.ui.services.tags import (
    rename_opponent_tag as rename_opponent_tag,
)
from fab_sideboard_companion.ui.services.tags import (
    rename_role_tag as rename_role_tag,
)
from fab_sideboard_companion.ui.services.tags import (
    set_core as set_core,
)
from fab_sideboard_companion.ui.services.tags import (
    set_opponent_heroes as set_opponent_heroes,
)
from fab_sideboard_companion.ui.services.tags import (
    set_role_tags as set_role_tags,
)
from fab_sideboard_companion.ui.services.tags import (
    tags_view as tags_view,
)

_SUBMODULES = (
    "core",
    "decks",
    "tags",
    "rules",
    "suggestions",
    "new_cards",
    "matchups",
    "pdf_export",
    "importing",
    "review_flow",
)


class _Door(types.ModuleType):
    """The package module: setting a name also sets it where it is defined.

    Screens call ``services.name`` while the submodules call each other by
    their own globals; tests (and only tests) replace names on ``services``,
    so a set is passed on to every submodule that has the name itself.
    """

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for module in _SUBMODULES:
            found = sys.modules.get(f"{__name__}.{module}")
            if found is not None and name in vars(found):
                setattr(found, name, value)


sys.modules[__name__].__class__ = _Door
