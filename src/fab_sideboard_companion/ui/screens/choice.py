"""The target choice (board 4): a new deck or a saved deck with the same hero."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.changes.sync import NEW_DECK, ChoiceReason
from fab_sideboard_companion.ui import flow, services, state
from fab_sideboard_companion.ui.screens.common import deck_url, label, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync import DeckChoice
    from fab_sideboard_companion.ui.models import ParsedSummary

_NEW = "Create a new deck"
_SYNC = "Sync into an existing deck"


def _what_was_read(parsed: ParsedSummary) -> None:
    facts = [f"**Exports:** {parsed.sources}"]
    if parsed.has_text and parsed.name is not None:
        facts.append(f"**Name:** {plain(parsed.name)}")
    facts.append(f"**Hero:** {plain(parsed.hero)}")
    fmt = services.format_name(parsed.format)
    if parsed.stated_format is None:
        fmt += " (from the hero)"
    facts.append(f"**Format:** {fmt}")
    link = parsed.deck_link
    shown = "none" if link is None else f"[{link}]({deck_url(link)})"
    facts.append(f"**Fabrary link:** {shown}")
    st.markdown(" &nbsp;·&nbsp; ".join(facts))


def _new_deck_button(label: str) -> None:
    go_col, cancel_col, _ = st.columns([2, 1, 4])
    if go_col.button(label, type="primary"):
        flow.stage(NEW_DECK)
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)


def draw() -> None:
    """Draw the target choice of the parsed exports."""
    choice = state.choice()
    exports = state.parsed()
    if choice is None or exports is None:
        flow.cancel()
        st.rerun()
    parsed = services.parsed_summary(exports)
    if choice.hero_mismatch is not None:
        st.title("Import or sync a deck")
        st.error(plain(choice.message))
        st.caption(
            f"The new deck takes the link; {plain(choice.hero_mismatch.deck.name)} "
            "keeps its own."
        )
        _new_deck_button("Import as a new deck")
        return
    st.title("Where should this export go?")
    error = state.text(state.CHOICE_ERROR)
    if error is not None:
        st.error(plain(error))
    _what_was_read(parsed)
    if not choice.deck_options:
        fmt = services.format_name(parsed.format)
        where = "" if parsed.stated_format is None else f" in {fmt}"
        st.info(
            f"{plain(choice.message)} No saved deck has the hero "
            f"{plain(parsed.hero)}{where}, so this export becomes a new deck."
        )
        _new_deck_button(_NEW)
        return
    st.info(plain(choice.message))
    _draw_options(choice, parsed)


def _draw_options(choice: DeckChoice, parsed: ParsedSummary) -> None:
    options = choice.deck_options
    fmt = services.format_name(parsed.format)
    if parsed.has_text and parsed.name is not None:
        new_caption = f"{label(parsed.name)} · {fmt}"
    else:
        new_caption = f"Named after the hero: {label(parsed.hero)} · {fmt}"
    ids = [option.target.deck_id for option in options]
    names = {option.target.deck_id: services.option_label(option) for option in options}
    pre = choice.preselected
    pre_index = ids.index(pre.deck_id) if pre is not None else None
    answer = st.radio(
        "Where should this export go?",
        [_NEW, _SYNC],
        captions=[new_caption, ""],
        index=1 if pre_index is not None else None,
    )
    if parsed.stated_format is None:
        box_label = f"Deck with {label(parsed.hero)} (any format)"
    else:
        box_label = f"Deck with {label(parsed.hero)} in {fmt}"
    picked = st.selectbox(
        box_label,
        ids,
        index=pre_index,
        format_func=lambda deck_id: names.get(deck_id, ""),
        placeholder="Choose a deck",
        disabled=answer != _SYNC,
    )
    count = f"{len(ids)} saved deck{'s' if len(ids) != 1 else ''} match."
    if parsed.stated_format is None:
        count += (
            " A decklist registration pdf states no format, so every saved deck with this hero is listed."
            " A sync from a decklist registration pdf alone never changes a deck's name or format."
        )
    elif choice.reason is ChoiceReason.LINK_MATCH:
        count = f"Preselected: the most recently modified deck with this link. {count}"
    elif pre_index is not None:
        count = f"Preselected: the open deck. {count}"
    st.caption(count)
    incomplete = answer is None or (answer == _SYNC and picked is None)
    go_col, cancel_col, _ = st.columns([1, 1, 4])
    if go_col.button("Continue", type="primary", disabled=incomplete):
        if answer == _NEW:
            flow.stage(NEW_DECK)
        else:
            flow.stage(next(o.target for o in options if o.target.deck_id == picked))
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)
