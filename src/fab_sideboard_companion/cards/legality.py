"""Per-format legality snapshot from the official card vault (cardvault.fabtcg.com).

The snapshot holds one entry per vault card with its Classic Constructed and
Silver Age status. It is committed and pinned by a SHA-256 in
``data/cards/legality.sha256`` (``sha256sum`` format), so legality stays fixed
until it is replaced (T31b builds legality from LSS's policy pages instead).
Mapping (``cards/mapping.py``) joins it to the card data by ``card_id``, the
vault's own id, which the card data CSV shares. See ``docs/card_data.md``.
"""

import hashlib
import json
import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.domain.enums import Format

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

VaultStatus = Literal["legal", "not legal", "banned", "restricted"]
"""A card's status in one format, as the vault spells it."""

LEGALITY_POINTER = "legality.sha256"
"""File in ``data/cards`` naming the pinned snapshot: ``<sha256>  <path>``."""


class LegalityError(ValueError):
    """The legality snapshot is missing, altered, inconsistent or incomplete."""


class VaultCard(BaseModel):
    """One vault card: its id, name, pitch and status per format.

    ``pitch`` is 0 for pitchless cards. ``checked`` is True when the status
    was read from the card's own vault page rather than the vault's
    per-format legal lists. ``living_legend`` marks a checked hero that is not
    legal in CC but legal in the vault's Living Legend format, i.e. a Living
    Legend.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    card_id: str
    name: str
    pitch: Literal[0, 1, 2, 3, 4]
    cc: VaultStatus
    sage: VaultStatus
    checked: bool = False
    living_legend: bool = False

    def status(self, fmt: Format) -> VaultStatus:
        """Return the status in ``fmt``."""
        return self.cc if fmt is Format.CC else self.sage


class LegalitySnapshot(BaseModel):
    """A legality snapshot: where and when it was fetched, and the cards.

    ``community_version`` names the community card data the snapshot was
    fetched next to (history only; it is no longer checked).
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source: str
    fetched: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    community_version: str
    requests: int
    cards: list[VaultCard]


class LegalityIndex:
    """Vault cards indexed by ``card_id``.

    Raises:
        LegalityError: if two entries have the same ``card_id``.

    """

    def __init__(self, cards: Iterable[VaultCard]) -> None:
        """Index the cards."""
        self._cards: dict[str, VaultCard] = {}
        for card in cards:
            if self._cards.setdefault(card.card_id, card) is not card:
                msg = f"legality snapshot lists {card.card_id!r} twice"
                raise LegalityError(msg)

    def __len__(self) -> int:
        """Return the number of cards."""
        return len(self._cards)

    def get(self, card_id: str) -> VaultCard | None:
        """Return the entry of a vault ``card_id``, or None."""
        return self._cards.get(card_id)


def parse_snapshot(content: bytes) -> LegalitySnapshot:
    """Validate snapshot JSON (parsed as data only, never executed)."""
    return LegalitySnapshot.model_validate(json.loads(content))


def load_snapshot(path: Path) -> LegalitySnapshot:
    """Read and validate a snapshot file."""
    return parse_snapshot(path.read_bytes())


def pinned_snapshot_path(data_dir: Path) -> tuple[Path, str]:
    """Return the pinned snapshot path and SHA-256 from ``data_dir/legality.sha256``.

    Raises:
        LegalityError: if the pointer file is missing or malformed.

    """
    pointer = data_dir / LEGALITY_POINTER
    if not pointer.is_file():
        msg = f"legality pointer not found at {pointer}"
        raise LegalityError(msg)
    parts = pointer.read_text(encoding="utf-8").split()
    if len(parts) != len(("sha256", "path")) or not re.fullmatch(
        r"[0-9a-f]{64}", parts[0]
    ):
        msg = f"{pointer}: expected one line '<sha256>  <path>'"
        raise LegalityError(msg)
    return data_dir / parts[1], parts[0]


def load_pinned_snapshot(data_dir: Path) -> LegalitySnapshot:
    """Load the snapshot named by ``data_dir/legality.sha256`` and check its hash.

    Raises:
        LegalityError: if the pointer or snapshot is missing, or the snapshot
            does not match the pinned SHA-256 (it was edited by hand).

    """
    path, expected = pinned_snapshot_path(data_dir)
    if not path.is_file():
        msg = f"legality snapshot not found at {path}"
        raise LegalityError(msg)
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected:
        msg = f"{path}: SHA-256 mismatch: expected {expected}, got {digest}"
        raise LegalityError(msg)
    return parse_snapshot(content)
