"""Tests of the schemas: how the service views are sent."""

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fab_sideboard_companion.api import schemas
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.services.views.models import (
    ZoneLine,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


def test_pitch_zero_is_sent() -> None:
    line = ZoneLine(1, CardKey("Talishar, the Lost Prince"), "weapon")
    sent = schemas.ZoneLineOut.model_validate(line).model_dump(mode="json")
    assert sent == {
        "count": 1,
        "key": {"name": "Talishar, the Lost Prince", "pitch": 0},
        "icon": "weapon",
    }


WEB = Path(__file__).parents[2] / "web"
_OPENAPI: dict[str, Any] = json.loads(
    (WEB / "openapi.json").read_text(encoding="utf-8")
)
_NOT_UI = ("client", "testing")

# Fields of an object the web uses whole, never one by one.
_USED_WHOLE = {
    ("RulePairOut", "second"),
    ("SettingsModel", "red"),
    ("SettingsModel", "yellow"),
    ("SettingsModel", "blue"),
}


def _refs(node: object) -> Iterator[str]:
    """Yield the names of the schemas ``node`` refers to."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref":
                yield str(value).rsplit("/", 1)[1]
            yield from _refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _refs(value)


def _response_schemas() -> dict[str, dict[str, Any]]:
    """Return every schema a response holds, at any depth."""
    schemas = _OPENAPI["components"]["schemas"]
    todo = [
        name
        for path in _OPENAPI["paths"].values()
        for operation in path.values()
        for name in _refs(operation["responses"])
    ]
    found: dict[str, dict[str, Any]] = {}
    while todo:
        name = todo.pop()
        if name not in found:
            found[name] = schemas[name]
            todo.extend(_refs(schemas[name]))
    return found


def test_the_web_reads_every_response_field() -> None:
    """A field no screen reads is not sent."""
    source = WEB / "src"
    code = "\n".join(
        path.read_text(encoding="utf-8")
        for path in source.rglob("*.ts*")
        if path.relative_to(source).parts[0] not in _NOT_UI
        and ".test." not in path.name
    )
    unread = {
        (name, field)
        for name, schema in _response_schemas().items()
        for field in schema.get("properties", {})
        if not re.search(rf"\.{field}\b", code)
    }
    assert unread == _USED_WHOLE


def test_response_fields_are_required() -> None:
    """A response field has no default, so none is silently left out."""
    optional = {
        name: sorted(missing)
        for name, schema in _response_schemas().items()
        if (
            missing := set(schema.get("properties", {}))
            - set(schema.get("required", ()))
        )
    }
    assert optional == {}
