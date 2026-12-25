"""The only door from the API to the library: thin calls, one session each.

Plain re-exports of what the ``api`` modules and the scripts read; nothing
else. The view models they return live in ``services/views/``; the startup modules
(``options``, ``review_db``) are read directly by the app's entry point, and
``startup`` and ``drafts`` for their types.
Tests patch a name where it is defined (``services.core.library``,
``services.core.today``, ...). A name the API reads here (``confirm_sync``,
``parse_items``, ...) can be patched here, which reaches only those reads,
not calls inside the package.

The database is opened once per file and process (``startup``, held
by a process cache, ``core._ProcessCache``); the card database is held the same way and
the engine comes from ``get_engine``, which already keeps one per file
(``core.library``). Every call opens its own session and closes it
before returning; writers commit, and any error rolls back. Callers keep deck
ids and the library's plain data (``ParsedExports``, ``DeckChoice``,
``StagedSync``, ``StagedChange``) across requests, never ``Deck`` rows.

Errors are the library's: ``ImportFailedError``, ``SyncError`` /
``StaleSyncError``, ``DeckNotFoundError``, ``LibraryFileError`` and the card data
errors in ``CARD_DATA_ERRORS``; the PDF export adds ``PdfUnavailableError``.

"""

from fab_sideboard_companion.services.about import (
    about_view as about_view,
)
from fab_sideboard_companion.services.core import (
    CARD_DATA_ERRORS as CARD_DATA_ERRORS,
    CardUpdateRunningError as CardUpdateRunningError,
    PdfSupportOutcome as PdfSupportOutcome,
    PdfUnavailableError as PdfUnavailableError,
    add_hero_alias as add_hero_alias,
    aliases_view as aliases_view,
    apply_card_data as apply_card_data,
    auto_archive as auto_archive,
    can_install_pdf_support as can_install_pdf_support,
    card_data_progress as card_data_progress,
    card_data_version as card_data_version,
    decks_need_card_data as decks_need_card_data,
    dismiss_card_update as dismiss_card_update,
    load_card_data as load_card_data,
    pdf_settings as pdf_settings,
    pending_card_update as pending_card_update,
    pitch_warning as pitch_warning,
    remove_hero_alias as remove_hero_alias,
    reset_pdf_settings as reset_pdf_settings,
    save_pdf_settings as save_pdf_settings,
    select_hero_alias as select_hero_alias,
    set_auto_archive as set_auto_archive,
    set_pitch_warning as set_pitch_warning,
    set_show_unreleased as set_show_unreleased,
    show_unreleased as show_unreleased,
    take_quiet_card_update as take_quiet_card_update,
    update_card_data as update_card_data,
    use_options as use_options,
)
from fab_sideboard_companion.services.deck_editing import (
    EditDraft as EditDraft,
    edit_is_clean as edit_is_clean,
    edit_leave_empty as edit_leave_empty,
    edit_move as edit_move,
    edit_open as edit_open,
    edit_reset_row as edit_reset_row,
    edit_save as edit_save,
    edit_toggle as edit_toggle,
    edit_view as edit_view,
)
from fab_sideboard_companion.services.decks import (
    deck_view as deck_view,
    delete_deck as delete_deck,
    list_decks as list_decks,
    rename_deck as rename_deck,
    set_pdf_split_mode as set_pdf_split_mode,
)
from fab_sideboard_companion.services.fetch_runner import (
    JobProgress as JobProgress,
)
from fab_sideboard_companion.services.grid import (
    matchup_grid as matchup_grid,
    share_swap as share_swap,
    share_swap_again as share_swap_again,
)
from fab_sideboard_companion.services.hero_art import (
    hero_art_file as hero_art_file,
    hero_art_view as hero_art_view,
)
from fab_sideboard_companion.services.import_box import (
    MAX_UPLOAD_BYTES as MAX_UPLOAD_BYTES,
)
from fab_sideboard_companion.services.importing import (
    box_state as box_state,
    confirm_sync as confirm_sync,
    deck_name as deck_name,
    import_new_deck as import_new_deck,
    parse_items as parse_items,
    stage_sync as stage_sync,
)
from fab_sideboard_companion.services.matchups import (
    acknowledge as acknowledge,
    acknowledge_everywhere as acknowledge_everywhere,
    acknowledge_pair as acknowledge_pair,
    create_living_legend_matchups as create_living_legend_matchups,
    create_target as create_target,
    create_variant as create_variant,
    delete_matchup as delete_matchup,
    matchup_delete_dialog as matchup_delete_dialog,
    matchup_page as matchup_page,
    matchups_tab as matchups_tab,
    rename_variant as rename_variant,
    set_fat_deck as set_fat_deck,
    set_matchup_turn_order as set_matchup_turn_order,
    set_note as set_note,
    set_turn_order_default as set_turn_order_default,
    target_options as target_options,
    variant_options as variant_options,
    withdraw_acknowledgment as withdraw_acknowledgment,
    withdraw_pair as withdraw_pair,
)
from fab_sideboard_companion.services.new_cards import (
    dismiss_new_card as dismiss_new_card,
    dismiss_new_card_for_matchup as dismiss_new_card_for_matchup,
    new_card_suggestions as new_card_suggestions,
)
from fab_sideboard_companion.services.pdf_export import (
    add_stat_tag as add_stat_tag,
    check_pdf_libraries as check_pdf_libraries,
    export_pdf as export_pdf,
    export_view as export_view,
    install_pdf_support as install_pdf_support,
    move_stat_tag as move_stat_tag,
    remove_stat_tag as remove_stat_tag,
    stats_view as stats_view,
)
from fab_sideboard_companion.services.plan_editor import (
    archive_suggested as archive_suggested,
    assign_hero as assign_hero,
    create_matchups as create_matchups,
    set_plan_copies as set_plan_copies,
    set_plan_equipment as set_plan_equipment,
)
from fab_sideboard_companion.services.review_flow import (
    apply_review as apply_review,
    choose_all as choose_all,
    choose_core as choose_core,
    choose_fix as choose_fix,
    choose_matchup as choose_matchup,
    discard_review as discard_review,
    pending_pick as pending_pick,
    review_view as review_view,
)
from fab_sideboard_companion.services.rules import (
    move_rule as move_rule,
)
from fab_sideboard_companion.services.shared_rules import (
    Who as Who,
    delete_shared_rule as delete_shared_rule,
    edit_shared_rule as edit_shared_rule,
    reach_of as reach_of,
    set_shared_rule_enabled as set_shared_rule_enabled,
    shared_rules_view as shared_rules_view,
)
from fab_sideboard_companion.services.startup import (
    app_status as app_status,
    startup_problem as startup_problem,
)
from fab_sideboard_companion.services.suggestions import (
    apply_suggestion as apply_suggestion,
    preview_by_key as preview_by_key,
    suggestion_entries as suggestion_entries,
)
from fab_sideboard_companion.services.tags import (
    add_opponent_tag as add_opponent_tag,
    move_ranked as move_ranked,
    rename_opponent_tag as rename_opponent_tag,
    set_core as set_core,
    set_opponent_heroes as set_opponent_heroes,
    set_role_tags as set_role_tags,
    tags_view as tags_view,
)
from fab_sideboard_companion.services.updating import (
    UpdateDraft as UpdateDraft,
    update_confirm as update_confirm,
    update_set_split as update_set_split,
    update_stage as update_stage,
    update_view as update_view,
)
