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
        "/api/icons": {"get": "icons"},
        "/api/decks": {"get": "decks"},
        "/api/decks/{deck_id}": {"get": "deck", "delete": "delete_deck"},
        "/api/decks/{deck_id}/pdf": {"get": "deck_pdf"},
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
        "/api/imports": {"post": "import_deck"},
        "/api/imports/check": {"post": "check_import"},
    }
    deck = document["paths"]["/api/decks/{deck_id}"]["get"]["responses"]
    for code in ("404", "422", "500", "503"):
        schema = deck[code]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ErrorOut"}
    assert "HTTPValidationError" not in document["components"]["schemas"]
    assert client.get("/docs").status_code == 404  # no pages loading CDN scripts
