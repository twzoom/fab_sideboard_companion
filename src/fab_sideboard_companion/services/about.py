"""The About text: the notice Legend Story Studios asks of third-party apps."""

from dataclasses import dataclass

from fab_sideboard_companion.domain.icons import CREDIT

LSS_NOTICE = (
    "FaB Sideboard Companion is in no way affiliated with Legend Story Studios. "
    "Legend Story Studios®, Flesh and Blood™, and set names are trademarks of "
    "Legend Story Studios. Flesh and Blood characters, cards, logos, and art are "
    "property of Legend Story Studios."
)
"""Shown word for word (owner decision); never change its wording."""


ART_CREDIT = "Hero art \N{COPYRIGHT SIGN} Legend Story Studios and its artists."
"""The credit for the heroes' art (owner decision: always shown with the notice)."""


@dataclass(frozen=True, slots=True)
class AboutView:
    """The About dialog's paragraphs: the LSS notice, the art and the icon credit."""

    notice: str
    art_credit: str
    credit: str


def about_view() -> AboutView:
    """Return the About text."""
    return AboutView(LSS_NOTICE, ART_CREDIT, CREDIT)
