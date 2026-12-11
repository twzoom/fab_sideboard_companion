"""The Default loadout section: slot rows of clickable items.

Each row lists every item that can go there; a worn one is a primary button,
an item the hero can't use is disabled with the reason as its help. A click
edits the worn state in ``state.WORN``. While the deck waits for a matchup
review the same rows are drawn disabled. The buttons carry their equipment
icon through the style sheet of ``icon_css``, keyed on the button key.
"""

from typing import TYPE_CHECKING
from urllib.parse import quote

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.icons import ICONS, VIEW_BOX
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import label
from fab_sideboard_companion.ui.screens.common import alert, names_text, plain

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.services.views.models import (
        ConflictView,
        EquipmentView,
        ItemChip,
        SlotRow,
        WornState,
    )

LEAVE_EMPTY = "Leave empty"
"""The button that answers a pending group with nothing equipped."""


_ICON_RULE = (
    '[class*="st-key-eq__"][class*="__i_{name}__"] button p::before {{content:"";'
    "display:inline-block;width:1.15em;height:1.15em;margin-right:0.4em;"
    "vertical-align:-0.2em;background-color:currentColor;"
    '-webkit-mask:url("{url}") center/contain no-repeat;'
    'mask:url("{url}") center/contain no-repeat}}'
)
_OPEN_ROW_RULE = '[class*="st-key-eqrow_open_"] {border-color:#f0a202}'
_LOCKED_WORN_RULE = (
    # Streamlit draws a disabled primary button like any disabled one.
    '[class*="st-key-eq__"] button[kind="primary"]:disabled '
    "{background-color:#C4213A;border-color:#C4213A;color:#fff;opacity:0.6}\n"
    '[class*="st-key-eq__"] button[kind="primary"]:disabled p {color:#fff}'
)


def icon_css() -> str:
    """Return the style sheet of the loadout buttons: their equipment icons.

    A button can't hold inline SVG, so each icon is a mask over the button's
    text color, chosen by the icon name in the button key
    (``..__i_<icon>__..``). Rows with an open pick get an orange border.
    """
    rules = [_OPEN_ROW_RULE, _LOCKED_WORN_RULE]
    for name, path in sorted(ICONS.items()):
        image = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{VIEW_BOX}">'
            f'<path d="{path}"/></svg>'
        )
        url = f"data:image/svg+xml,{quote(image)}"
        rules.append(_ICON_RULE.format(name=name, url=url))
    return "\n".join(rules)


def current_worn(staged_worn: WornState) -> WornState:
    """Return the edit's worn state: the edited one, or ``staged_worn``."""
    return state.worn() or staged_worn


def _toggle(worn: WornState, row: str, chip: ItemChip, decklist: DeckList) -> None:
    state.put(state.REVIEW_ERROR, None)
    try:
        now = current_worn(worn)
        found = services.toggle(now, row, chip, decklist)
        state.put(state.WORN, found)
    except ValueError as error:
        state.put(state.REVIEW_ERROR, str(error))


def _leave_empty(worn: WornState, subject: str) -> None:
    state.put(state.WORN, services.leave_empty(current_worn(worn), subject))


def _chip_label(chip: ItemChip, keys: Sequence[CardKey]) -> str:
    """Return the button label: the name, with the pitch if a name repeats."""
    same = len({key for key in keys if key.name == chip.key.name}) > 1
    text = str(chip.key) if same else chip.key.name
    if chip.note:
        text += f" ({chip.note})"
    if chip.left:
        text += f" · {chip.left} left"
    return label(text)


def _chip(
    row: SlotRow,
    chip: ItemChip,
    worn: WornState | None,
    decklist: DeckList | None,
) -> None:
    keys = [other.key for other in row.chips]
    live = worn is not None and decklist is not None
    # ``icon_css`` and ``scripts/ui_screenshots.py`` (a pending group's
    # candidates, ``eq__<subject>__``) match on this key; check the class names
    # in a browser after changing it.
    st.button(
        _chip_label(chip, keys),
        key=(
            f"eq__{chip.waits or 'item'}__{row.group}__i_{chip.icon}__"
            f"{chip.key}__{chip.copy}"
        ),
        type="primary" if chip.worn else "secondary",
        disabled=not live or bool(chip.reason),
        help=plain(chip.reason) if chip.reason else None,
        on_click=_toggle if live else None,
        args=(worn, row.group, chip, decklist) if live else None,
    )


def _row(row: SlotRow, worn: WornState | None, decklist: DeckList | None) -> None:
    kind = "open" if row.pending else "slot"
    with st.container(border=True, key=f"eqrow_{kind}_{row.group}"):
        name, items = st.columns([1, 7], vertical_alignment="center")
        name.markdown(f"**{row.group}**")
        with items, st.container(horizontal=True, vertical_alignment="center"):
            for chip in row.chips:
                _chip(row, chip, worn, decklist)
            if not row.chips:
                st.caption("nothing in the deck")
            if row.leave_empty and worn is not None:
                st.button(
                    LEAVE_EMPTY,
                    key=f"leave_empty_{row.leave_empty}",
                    type="tertiary",
                    on_click=_leave_empty,
                    args=(worn, row.leave_empty),
                )
            if row.left_empty:
                st.caption("left empty")


def _group_line(group: ConflictView) -> str:
    return f"- {plain(group.title)}: {names_text(tuple(group.copies))}"


def draw_warning(
    intro: str, groups: Sequence[ConflictView], worn: WornState | None
) -> None:
    """Draw the open-slot warning; it goes once every group is answered.

    The "modular" group has no row of its own, so its "Leave empty" is here.
    """
    if not groups:
        return
    lines = "\n".join(_group_line(group) for group in groups)
    alert(
        "warning",
        f"{intro} Wear one of each group's items, or leave it empty:\n\n{lines}",
    )
    if worn is not None and any(g.subject == "modular" for g in groups):
        st.button(
            "Leave Modular equipment empty",
            key="leave_empty_modular",
            on_click=_leave_empty,
            args=(worn, "modular"),
        )


def draw_rows(
    view: EquipmentView, worn: WornState | None, decklist: DeckList | None
) -> None:
    """Draw the slot rows; without ``worn`` every button is disabled."""
    st.html(f"<style>{icon_css()}</style>")
    for row in view.rows:
        _row(row, worn, decklist)


def draw_heading(hero: str) -> None:
    """Draw the section's title and how to use it."""
    st.subheader("Default loadout")
    st.caption(
        f"What {plain(hero)} wears with no sideboarding. Click an item to wear it, "
        "click it again to take it off."
    )
