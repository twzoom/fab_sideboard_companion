"""The target choice: a new deck or a saved deck with the same hero."""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.sync_target import NEW_DECK, ChoiceReason
from fab_sideboard_companion.ui import flow, state
from fab_sideboard_companion.ui.screens.common import deck_url, label, plain

if TYPE_CHECKING:
    from fab_sideboard_companion.changes.sync_target import DeckChoice
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.services.views.models import ParsedSummary

_NEW = "Create a new deck"
_SYNC = "Sync into an existing deck"


def _what_was_read(parsed: ParsedSummary) -> None:
    facts = [f"**Exports:** {parsed.sources}"]
    if parsed.has_text and parsed.name is not None:
        facts.append(f"**Name:** {plain(parsed.name)}")
    facts.append(f"**Hero:** {plain(parsed.hero)}")
    if parsed.format is None:
        fmt = "choose below"
    else:
        fmt = services.format_name(parsed.format)
        if parsed.stated_format is None:
            fmt += " (from the hero)"
    facts.append(f"**Format:** {fmt}")
    link = parsed.deck_link
    shown = "none" if link is None else f"[{link}]({deck_url(link)})"
    facts.append(f"**Fabrary link:** {shown}")
    st.markdown(" &nbsp;·&nbsp; ".join(facts))


def _format_pick(parsed: ParsedSummary, *, enabled: bool = True) -> Format | None:
    return st.selectbox(
        "Format",
        parsed.format_options,
        index=None,
        format_func=services.format_name,
        placeholder="Choose a format",
        disabled=not enabled,
        key=state.CHOICE_FORMAT,
    )


def _init(key: str, value: object) -> None:
    """Preselect a widget once (never ``index=``: the state holds the pick)."""
    if key not in st.session_state:
        st.session_state[key] = value


def _no_legal_format_warning(parsed: ParsedSummary) -> None:
    # Selected by an empty ``legal_formats``, never by the options' length.
    st.warning(
        f"{plain(parsed.hero)} is not legal in any format. Pick the format the deck "
        "is for: the deck page will show the hero's legality error."
    )


def _new_deck_button(
    text: str, fmt: Format | None = None, *, disabled: bool = False
) -> None:
    go_col, cancel_col, _ = st.columns([2, 1, 4])
    if go_col.button(text, type="primary", disabled=disabled):
        flow.stage(NEW_DECK, fmt)
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)


def _new_deck_only(parsed: ParsedSummary) -> None:
    """Draw the new deck's format dropdown (while open) and its buttons."""
    if parsed.format is not None:
        _new_deck_button(_NEW)
        return
    picked = _format_pick(parsed)
    if parsed.legal_formats:
        st.caption(
            "A decklist registration pdf states no format, and "
            f"{label(parsed.hero)} is legal in {parsed.legal_titles}. Later syncs "
            "keep the format you pick."
        )
    else:
        _no_legal_format_warning(parsed)
    _new_deck_button(_NEW, picked, disabled=picked is None)


def draw() -> None:
    """Draw the target choice of the parsed exports."""
    choice = state.choice()
    exports = state.parsed()
    if exports is None or (choice is None and not state.format_step()):
        flow.cancel()
        st.rerun()
    parsed = services.parsed_summary(exports)
    if choice is not None and choice.hero_mismatch is not None:
        st.title("Import Deck")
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
    if choice is None:
        st.info(
            f"Nothing is saved yet. No saved deck has the hero {plain(parsed.hero)}, "
            "so this export becomes a new deck."
        )
        _new_deck_only(parsed)
        return
    if not choice.deck_options:
        stated = parsed.stated_format
        where = "" if stated is None else f" in {services.format_name(stated)}"
        st.info(
            f"{plain(choice.message)} No saved deck has the hero "
            f"{plain(parsed.hero)}{where}, so this export becomes a new deck."
        )
        _new_deck_only(parsed)
        return
    st.info(plain(choice.message))
    _draw_options(choice, parsed)


def _copy_pick(*, enabled: bool) -> int | None:
    """Draw the "Copy plan from" picker of a new deck; return the picked deck."""
    exports = state.parsed()
    sources = {} if exports is None else dict(services.copy_sources(exports))
    if not sources:
        return None
    picked = st.selectbox(
        "Copy plan from",
        list(sources),
        index=None,
        format_func=lambda deck_id: label(sources.get(deck_id, "")),
        placeholder="No deck: start empty",
        disabled=not enabled,
        key=state.CHOICE_COPY,
    )
    if enabled and picked is not None:
        st.caption(
            "Copies tags, rules, matchups, opponent tags and statistic tags. Not the "
            "decklist, names or link. Rules naming cards the new deck lacks show "
            "Errors until you fix them: nothing is deleted."
        )
    return picked if enabled else None


def _draw_options(choice: DeckChoice, parsed: ParsedSummary) -> None:
    options = choice.deck_options
    suffix = (
        "" if parsed.format is None else f" · {services.format_name(parsed.format)}"
    )
    if parsed.has_text and parsed.name is not None:
        new_caption = f"{label(parsed.name)}{suffix}"
    else:
        new_caption = f"Named after the hero: {label(parsed.hero)}{suffix}"
    ids = [option.target.deck_id for option in options]
    names = {option.target.deck_id: services.option_label(option) for option in options}
    pre = choice.preselected
    pre_id = pre.deck_id if pre is not None and pre.deck_id in ids else None
    _init(state.CHOICE_ANSWER, None if pre_id is None else _SYNC)
    _init(state.CHOICE_DECK, pre_id)
    answer = st.radio(
        "Where should this export go?",
        [_NEW, _SYNC],
        captions=[new_caption, ""],
        index=None,
        key=state.CHOICE_ANSWER,
    )
    new_format = None
    if parsed.format is None:
        new_format = _format_pick(parsed, enabled=answer == _NEW)
        if not parsed.legal_formats:
            _no_legal_format_warning(parsed)
    copy_from = _copy_pick(enabled=answer == _NEW)
    if parsed.stated_format is None:
        box_label = f"Deck with {label(parsed.hero)} (any format)"
    else:
        fmt = services.format_name(parsed.stated_format)
        box_label = f"Deck with {label(parsed.hero)} in {fmt}"
    picked = st.selectbox(
        box_label,
        ids,
        index=None,
        format_func=lambda deck_id: names.get(deck_id, ""),
        placeholder="Choose a deck",
        disabled=answer != _SYNC,
        key=state.CHOICE_DECK,
    )
    count = f"{len(ids)} saved deck{'s' if len(ids) != 1 else ''} match."
    if parsed.stated_format is None:
        count += (
            " A decklist registration pdf states no format, so every saved deck with this hero is listed."
            " A sync from a decklist registration pdf alone never changes a deck's name or format."
        )
    elif choice.reason is ChoiceReason.LINK_MATCH:
        count = f"Preselected: the most recently modified deck with this link. {count}"
    elif pre_id is not None:
        count = f"Preselected: the open deck. {count}"
    st.caption(count)
    incomplete = (
        answer is None
        or (answer == _SYNC and picked is None)
        or (answer == _NEW and parsed.format is None and new_format is None)
    )
    go_col, cancel_col, _ = st.columns([1, 1, 4])
    if go_col.button("Continue", type="primary", disabled=incomplete):
        if answer == _NEW:
            flow.stage(NEW_DECK, new_format, copy_from)
        else:
            flow.stage(next(o.target for o in options if o.target.deck_id == picked))
        st.rerun()
    cancel_col.button("Cancel", on_click=flow.cancel)
