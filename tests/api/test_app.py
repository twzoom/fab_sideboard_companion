"""Tests of the application: the hosts it answers and its OpenAPI document."""

from fastapi.testclient import TestClient

from fab_sideboard_companion.api.app import create_app


def test_other_host_is_refused() -> None:
    """A page whose name resolves to this machine can't read the API."""
    with TestClient(create_app(), base_url="http://attacker.example") as client:
        answer = client.get("/api/status")
    assert answer.status_code == 400
    with TestClient(create_app(), base_url="http://localhost:8000") as client:
        assert client.get("/api/openapi.json").status_code == 200


def test_openapi_names_every_route(client: TestClient) -> None:
    answer = client.get("/api/openapi.json")
    assert answer.status_code == 200
    document = answer.json()
    operations = {
        path: {method: op["operationId"] for method, op in methods.items()}
        for path, methods in document["paths"].items()
    }
    assert operations == {
        "/api/status": {"get": "status"},
        "/api/about": {"get": "about"},
        "/api/settings": {"get": "settings", "put": "save_settings"},
        "/api/heroes/art": {"get": "hero_art"},
        "/api/heroes/art/{hero}": {"get": "hero_art_image"},
        "/api/aliases": {
            "get": "aliases",
            "post": "add_alias",
            "delete": "remove_alias",
        },
        "/api/aliases/selected": {"put": "select_alias"},
        "/api/card-data": {"get": "card_data"},
        "/api/card-data/update": {"post": "update_card_data"},
        "/api/card-data/progress": {"get": "card_data_progress"},
        "/api/pdf-support/install": {"post": "install_pdf_support"},
        "/api/card-data/dismiss": {"post": "dismiss_card_update"},
        "/api/card-data/quiet": {"post": "take_quiet_update"},
        "/api/icons": {"get": "icons"},
        "/api/decks": {"get": "decks"},
        "/api/decks/{deck_id}": {"get": "deck", "delete": "delete_deck"},
        "/api/decks/{deck_id}/pdf": {"get": "deck_pdf"},
        "/api/decks/{deck_id}/print": {"get": "print_view"},
        "/api/decks/{deck_id}/pdf-preview": {"post": "pdf_preview"},
        "/api/decks/{deck_id}/pdf-stats": {
            "get": "pdf_stats",
            "post": "add_pdf_stat",
            "delete": "remove_pdf_stat",
        },
        "/api/decks/{deck_id}/pdf-stats/order": {"put": "move_pdf_stat"},
        "/api/pdf-settings": {
            "get": "pdf_settings",
            "put": "save_pdf_settings",
            "delete": "reset_pdf_settings",
        },
        "/api/decks/{deck_id}/edit": {"get": "deck_edit"},
        "/api/decks/{deck_id}/edit/moves": {"post": "move_copy"},
        "/api/decks/{deck_id}/edit/reset": {"post": "reset_row"},
        "/api/decks/{deck_id}/edit/items": {"post": "toggle_item"},
        "/api/decks/{deck_id}/edit/leave-empty": {"post": "leave_empty"},
        "/api/decks/{deck_id}/edit/save": {"post": "save_edit"},
        "/api/edits": {"delete": "cancel_edit"},
        "/api/decks/{deck_id}/tags": {"get": "deck_tags"},
        "/api/decks/{deck_id}/tags/roles": {"put": "set_card_tags"},
        "/api/decks/{deck_id}/tags/core": {"put": "set_card_core"},
        "/api/decks/{deck_id}/tags/order": {"put": "move_ranked_card"},
        "/api/decks/{deck_id}/name": {"put": "rename_deck"},
        "/api/decks/{deck_id}/turn-order": {"put": "set_turn_order"},
        "/api/decks/{deck_id}/split-mode": {"put": "set_split_mode"},
        "/api/decks/{deck_id}/matchups": {"get": "matchups", "post": "create_matchups"},
        "/api/decks/{deck_id}/matchups/acknowledge": {"post": "acknowledge_everywhere"},
        "/api/decks/{deck_id}/matchups/living-legends": {
            "post": "create_living_legend_matchups"
        },
        "/api/decks/{deck_id}/matchups/archive": {"post": "archive_heroes"},
        "/api/decks/{deck_id}/matchups/grid": {"get": "matchup_grid"},
        "/api/decks/{deck_id}/shared-swaps": {"post": "share_swap"},
        "/api/decks/{deck_id}/matchup": {"get": "matchup", "delete": "delete_matchup"},
        "/api/decks/{deck_id}/matchup/variant-options": {"get": "variant_options"},
        "/api/decks/{deck_id}/matchup/variant": {"post": "create_variant"},
        "/api/decks/{deck_id}/matchup/variant-name": {"put": "rename_variant"},
        "/api/decks/{deck_id}/matchup/delete-dialog": {"get": "delete_dialog"},
        "/api/decks/{deck_id}/matchups/targets": {"get": "target_options"},
        "/api/decks/{deck_id}/matchups/target": {"post": "create_target"},
        "/api/decks/{deck_id}/matchup/copies": {"put": "set_plan_copies"},
        "/api/decks/{deck_id}/matchup/equipment": {"put": "set_plan_equipment"},
        "/api/decks/{deck_id}/matchup/note": {"put": "set_plan_note"},
        "/api/decks/{deck_id}/matchup/turn-order": {"put": "set_plan_turn_order"},
        "/api/decks/{deck_id}/matchup/acknowledge": {"post": "acknowledge_flag"},
        "/api/decks/{deck_id}/matchup/withdraw": {"post": "withdraw_flag"},
        "/api/decks/{deck_id}/matchup/acknowledge-pair": {"post": "acknowledge_pair"},
        "/api/decks/{deck_id}/matchup/withdraw-pair": {"post": "withdraw_pair"},
        "/api/decks/{deck_id}/matchup/hero": {"post": "pick_hero"},
        "/api/decks/{deck_id}/shared-rules": {"get": "shared_rules"},
        "/api/decks/{deck_id}/shared-rules/reach": {"post": "shared_rule_reach"},
        "/api/decks/{deck_id}/shared-rules/{rule_id}": {
            "put": "edit_shared_rule",
            "delete": "delete_shared_rule",
        },
        "/api/decks/{deck_id}/shared-rules/{rule_id}/move": {
            "post": "move_shared_rule"
        },
        "/api/decks/{deck_id}/shared-rules/{rule_id}/plans": {
            "put": "set_shared_rule_on"
        },
        "/api/decks/{deck_id}/groups": {"post": "add_group"},
        "/api/decks/{deck_id}/groups/{name}/heroes": {"put": "set_group_heroes"},
        "/api/decks/{deck_id}/groups/{name}/name": {"put": "rename_group"},
        "/api/decks/{deck_id}/suggestions/preview": {"post": "preview_suggestion"},
        "/api/decks/{deck_id}/suggestions/apply": {"post": "apply_suggestion"},
        "/api/imports": {"post": "import_deck"},
        "/api/imports/check": {"post": "check_import"},
        "/api/decks/{deck_id}/new-cards": {"get": "new_cards"},
        "/api/decks/{deck_id}/matchup/new-cards": {"get": "matchup_new_cards"},
        "/api/decks/{deck_id}/new-cards/dismiss": {"post": "dismiss_new_card"},
        "/api/decks/{deck_id}/new-cards/dismiss-matchup": {
            "post": "dismiss_new_card_for_matchup"
        },
        "/api/decks/{deck_id}/update": {"post": "stage_update"},
        "/api/decks/{deck_id}/update/split": {"post": "set_update_split"},
        "/api/decks/{deck_id}/update/confirm": {"post": "confirm_update"},
        "/api/updates": {"delete": "cancel_update"},
        "/api/decks/{deck_id}/review": {
            "get": "deck_review",
            "delete": "discard_review",
        },
        "/api/decks/{deck_id}/review/choice": {"put": "choose_review_matchup"},
        "/api/decks/{deck_id}/review/choice-all": {"put": "choose_review_all"},
        "/api/decks/{deck_id}/review/core": {"put": "choose_review_core"},
        "/api/decks/{deck_id}/review/fix": {"put": "choose_review_fix"},
        "/api/decks/{deck_id}/review/apply": {"post": "apply_review"},
    }
    deck = document["paths"]["/api/decks/{deck_id}"]["get"]["responses"]
    for code in ("404", "422", "500", "503"):
        schema = deck[code]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ErrorOut"}
    assert "HTTPValidationError" not in document["components"]["schemas"]
    assert client.get("/docs").status_code == 404  # no pages loading CDN scripts
