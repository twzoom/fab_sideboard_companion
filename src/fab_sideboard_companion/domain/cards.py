"""Card identity and card model."""

from dataclasses import dataclass

from fab_sideboard_companion.domain.enums import Pitch


@dataclass(frozen=True, order=True, slots=True)
class CardKey:
    """Identity of a card: name plus pitch.

    Copy limits, tags, rules and counts all use this key. Pitchless cards use
    ``Pitch.WHITE``, never ``None``. Keys sort by name, then pitch, so the white
    version of a name sorts before its pitched versions.
    """

    name: str
    pitch: Pitch = Pitch.WHITE

    def __post_init__(self) -> None:
        """Reject blank names."""
        if not self.name.strip():
            msg = "CardKey name must not be blank"
            raise ValueError(msg)

    def __str__(self) -> str:
        """Return ``"Name (red)"``, or just ``"Name"`` for white cards."""
        if self.pitch is Pitch.WHITE:
            return self.name
        return f"{self.name} ({self.pitch.name.lower()})"
