"""Per-format legality snapshot from the official card vault (cardvault.fabtcg.com).

``scripts/fetch_legality.py`` writes the snapshot: one entry per vault card with
its Classic Constructed and Silver Age status. It is committed and pinned by a
SHA-256 in ``data/cards/legality.sha256`` (``sha256sum`` format), so legality stays
fixed until the owner fetches a new one. Mapping (``cards/mapping.py``) takes
legality and bans from it and keeps the community data set for everything else.

The vault and the community data set spell some names differently (``||``
for split cards, apostrophes, accents, case, a few typos), so entries are
matched on ``vault_key``: a normalized name plus the pitch, never the vault's
slug. See ``docs/card_data.md``.
"""

import hashlib
import json
import re
import unicodedata
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from fab_sideboard_companion.domain.enums import Format

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from fab_sideboard_companion.domain.cards import CardKey

VaultStatus = Literal["legal", "not legal", "banned", "restricted"]
"""A card's status in one format, as the vault spells it."""

VAULT_FORMATS = {Format.CC: "Classic Constructed", Format.SAGE: "Silver Age"}
"""The vault's name of each format."""

VAULT_NAME_ALIASES = {"Ezy Sqeez Bookie Syndicate": "Ez Sqeez Bookie Syndicate"}
"""Vault name -> community name, for names normalization cannot match."""

LEGALITY_POINTER = "legality.sha256"
"""File in ``data/cards`` naming the pinned snapshot: ``<sha256>  <path>``."""

_QUOTES = re.compile(r"[\"'`\u2018\u2019]")


class LegalityError(ValueError):
    """The legality snapshot is missing, altered or inconsistent."""


class VaultCard(BaseModel):
    """One vault card: name, pitch and its status per format.

    ``pitch`` is 0 for pitchless cards. ``checked`` is True when the status
    was read from the card's own vault page; otherwise it comes from the
    vault's per-format legal lists (see ``scripts/fetch_legality.py``).
    ``living_legend`` marks a checked hero that is not legal in CC but legal in
    the vault's Living Legend format, i.e. a Living Legend.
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
    """A legality snapshot: where and when it was fetched, and the cards."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source: str
    fetched: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    community_version: str
    requests: int
    cards: list[VaultCard]


def normalize_name(name: str) -> str:
    """Normalize a card name for matching vault and community names.

    Applies ``VAULT_NAME_ALIASES``, writes split cards as ``A // B``, drops
    accents, quotes and apostrophes, treats hyphens as spaces and ignores case
    and repeated spaces: ``"Tremor of i'Arathael"`` and ``"Tremor of
    íArathael"`` both become ``"tremor of iarathael"``.
    """
    text = VAULT_NAME_ALIASES.get(name, name).replace("||", " // ")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = _QUOTES.sub("", text.casefold()).replace("-", " ")
    return " ".join(text.split())


def vault_key(name: str, pitch: int) -> tuple[str, int]:
    """Return the matching key of a card: normalized name and pitch (0 for none)."""
    return normalize_name(name), int(pitch)


def _merge_fields(card: VaultCard) -> tuple[str, str, bool, bool]:
    """Return the fields two duplicate vault entries must agree on."""
    return card.cc, card.sage, card.living_legend, card.checked


class LegalityIndex:
    """Vault cards indexed by ``vault_key``.

    The vault lists a few cards twice under one name (e.g. ``Olé``); such
    duplicates merge when their statuses, ``living_legend`` and ``checked``
    agree, so the merged entry never depends on the vault's order.

    Raises:
        LegalityError: if two entries with the same key disagree.

    """

    def __init__(self, cards: Iterable[VaultCard]) -> None:
        """Index the cards."""
        self._cards: dict[tuple[str, int], VaultCard] = {}
        for card in cards:
            key = vault_key(card.name, card.pitch)
            other = self._cards.setdefault(key, card)
            if _merge_fields(other) != _merge_fields(card):
                msg = (
                    f"vault cards {other.card_id!r} and {card.card_id!r} share a "
                    "name and pitch but differ in legality, Living Legend or checked"
                )
                raise LegalityError(msg)

    def __len__(self) -> int:
        """Return the number of distinct keys."""
        return len(self._cards)

    def get(self, key: CardKey) -> VaultCard | None:
        """Return the vault card for a community ``CardKey``, or None."""
        return self._cards.get(vault_key(key.name, key.pitch))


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
        msg = (
            f"legality pointer not found at {pointer}; "
            "run `uv run python scripts/fetch_legality.py` to fetch a snapshot"
        )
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
