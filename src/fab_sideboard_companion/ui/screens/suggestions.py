"""Rule suggestions: Rules tab list, matchup flags, offer box, preview.

Keys: ``sg_preview_<n>``, ``sg_dismiss_<n>``, ``sg_offer_review``,
``sg_offer_dismiss``, on the matchup page ``mu_sg_preview_<n>`` and
``mu_sg_dismiss_<n>``, and on the preview page ``sg_back``, ``sg_tag``,
``sg_keep_<plan>``, ``sg_apply``, ``sg_cancel``.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.changes.suggestion_apply import StaleSuggestionError
from fab_sideboard_companion.domain.flags import FlagLevel
from fab_sideboard_companion.domain.rules import new_rule_id
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.suggestions import MissingTag
from fab_sideboard_companion.services.views import suggestion_views as sv
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.markup import spans_md
from fab_sideboard_companion.ui.screens.common import alert, card_md, label, plain
from fab_sideboard_companion.ui.state import Flash

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.engine.suggestions import Suggestion

_ACCEPT = "accept"
_KEEP = "keep"
_CHOICES = {_ACCEPT: "Accept the change", _KEEP: "Keep as it is"}
_TAG_KEY = "sg_tag"
_LOADOUT_MESSAGE = "Pick the default loadout on the Deck tab first."
_GONE_MESSAGE = "This suggestion no longer applies."
_RENAMED_MESSAGE = "The tag name changed: check the preview, then apply again."


def _open_rows(deck_id: int) -> list[sv.SuggestionRow]:
    dismissed = state.dismissed_suggestions(deck_id)
    return [r for r in services.suggestions(deck_id) if r.suggestion not in dismissed]


def _preview(suggestion: Suggestion, plan: PlanKey | None = None) -> None:
    state.open_suggestion(suggestion, new_rule_id(), plan)


def draw_section(deck_id: int) -> None:
    """Draw the Rules tab's "Suggestions (n)" list; nothing without any."""
    editor = state.rule_editor()
    if editor is not None and editor.hero is None:
        return
    rows = _open_rows(deck_id)
    if not rows:
        return
    expanded = state.get(state.SUGGESTIONS_EXPANDED) is True
    with st.expander(f"Suggestions ({len(rows)})", expanded=expanded):
        for index, row in enumerate(rows):
            with st.container(border=True):
                text, preview, dismiss = st.columns(
                    [6, 1, 1], vertical_alignment="center"
                )
                text.markdown(spans_md(row.text))
                text.caption(label(row.heroes))
                preview.button(
                    "Preview",
                    key=f"sg_preview_{index}",
                    type="primary",
                    on_click=_preview,
                    args=(row.suggestion,),
                )
                dismiss.button(
                    "Dismiss",
                    key=f"sg_dismiss_{index}",
                    on_click=state.dismiss_suggestion,
                    args=(deck_id, row.suggestion),
                )


def matchup_rows(deck_id: int, plan: PlanKey) -> list[sv.SuggestionRow]:
    """Return the suggestions the matchup page of ``plan`` shows as info flags.

    None while a hero rule is edited there: "Preview" would drop the draft.
    """
    editor = state.rule_editor()
    if editor is not None and editor.hero is not None:
        return []
    return sv.rows_for_hero(_open_rows(deck_id), plan.hero.name)


def flag_text(row: sv.SuggestionRow) -> str:
    """Return the Markdown of a row shown as a matchup's info flag."""
    return f"Rule suggestion: {spans_md(row.text)}  \n:gray[{label(row.heroes)}]"


def draw_flags(deck_id: int, plan: PlanKey, rows: list[sv.SuggestionRow]) -> None:
    """Draw a matchup's suggestions as info flags with "Preview" and "Dismiss"."""
    for index, row in enumerate(rows):
        text, preview, dismiss = st.columns([6, 1, 1], vertical_alignment="center")
        with text:
            alert("info", flag_text(row))
        preview.button(
            "Preview",
            key=f"mu_sg_preview_{index}",
            type="primary",
            on_click=_preview,
            args=(row.suggestion, plan),
        )
        dismiss.button(
            "Dismiss",
            key=f"mu_sg_dismiss_{index}",
            on_click=state.dismiss_suggestion,
            args=(deck_id, row.suggestion),
        )


def _drop_offer() -> None:
    st.session_state.pop(state.SUGGESTION_OFFER, None)


def draw_offer(deck_id: int) -> None:
    """Draw the "rule suggestions found" box after a matchup import."""
    if state.get(state.SUGGESTION_OFFER) != deck_id:
        return
    count = len(_open_rows(deck_id))
    if not count:
        return
    with st.container(border=True):
        plural = "" if count == 1 else "s"
        st.markdown(f"**{count} rule suggestion{plural} found in your matchups.**")
        review, later, _ = st.columns([2, 1, 5])
        review.button(
            "Review suggestions",
            key="sg_offer_review",
            type="primary",
            on_click=state.review_suggestions,
        )
        later.button("Not now", key="sg_offer_dismiss", on_click=_drop_offer)


def _back() -> None:
    """Return to the matchup the preview was opened from, else to the Rules tab."""
    opened = state.opened_suggestion()
    state.drop_suggestion_page()
    if opened is not None and opened.plan is not None:
        state.open_matchup(opened.plan)
        return
    state.go(state.Page.HOME)
    st.session_state[state.DECK_TABS] = "Rules"


def _apply(deck_id: int) -> None:
    shown = state.shown_preview()
    if shown is None:
        return
    typed = (state.text(_TAG_KEY) or "").strip()
    if shown.plan.tag_name is not None and typed != state.text(state.SUGGESTION_NAME):
        # The name changed with this click: the preview drawn last is not it.
        state.put(state.SUGGESTION_ERROR, _RENAMED_MESSAGE)
        return
    keep = frozenset(
        e.plan
        for e in shown.entries
        if st.session_state.get(f"sg_keep_{e.plan}") == _KEEP
    )
    try:
        services.apply_suggestion(deck_id, shown, keep)
    except (StaleSuggestionError, LoadoutChoiceNeededError) as error:
        state.put(state.SUGGESTION_ERROR, str(error))
        return
    except DeckNotFoundError:
        return
    state.flash(Flash.TOAST, "Rule added.")
    _back()


def _side(title: str, side: sv.SideView) -> None:
    result = side.result
    st.markdown(f"**{title}**")
    st.caption(f"Match deck {result.match_deck_count}")
    lines = []
    for word, found in (("Out", result.outs), ("In", result.ins)):
        if found:
            cards = ", ".join(f"{n}x {card_md(key)}" for n, key in found)
            lines.append(f"{word}: {cards}")
    for row in result.loadout:
        if row.changed:
            key = row.line.key
            lines.append(f"Loadout: {':gray[empty]' if key is None else card_md(key)}")
    st.markdown("  \n".join(lines) or ":gray[no changes]", unsafe_allow_html=True)
    for level, message in side.new_flags:
        alert("error" if level is FlagLevel.ERROR else "warning", plain(message))


def _entry(entry: sv.EntryView) -> None:
    key = f"sg_keep_{entry.plan}"
    seen = f"sg_default_{entry.plan}"
    if key not in st.session_state or state.get(seen) != entry.default_keep:
        # A changed preview starts over from its own default.
        st.session_state[key] = _KEEP if entry.default_keep else _ACCEPT
        state.put(seen, entry.default_keep)
    with st.container(border=True):
        name, choice = st.columns([3, 3], vertical_alignment="center")
        badge = "" if entry.in_pattern else " :gray-badge[not in the pattern]"
        name.markdown(f"**{label(entry.label)}**{badge}")
        if entry.default_keep:
            name.caption(
                "Its copies differ from the rule's count."
                if entry.in_pattern
                else "This plan doesn't have the whole swap, so it starts on keep."
            )
        choice.radio(
            f"Choice for {label(entry.label)}",
            list(_CHOICES),
            format_func=_CHOICES.__getitem__,
            horizontal=True,
            key=key,
            label_visibility="collapsed",
        )
        now, after = st.columns(2)
        with now:
            _side("Now", entry.now)
        with after:
            _side("With the rule", entry.after)


def preview_head_md(title: str, caption: str, blocked: str) -> tuple[str, str, str]:
    """Return the preview's plain heading, caption and blocked line, escaped."""
    return label(title), label(caption), label(blocked)


def _missing_head(deck_id: int, suggestion: MissingTag) -> bool:
    """Draw heading and heroes above the tag name box; ``False``: it is gone."""
    heading = services.suggestion_heading(deck_id, suggestion)
    if heading is None:
        st.info(_GONE_MESSAGE)
        return False
    st.subheader(label(heading))
    for row in services.suggestions(deck_id):
        if row.suggestion == suggestion:
            st.caption(label(row.heroes))
    return True


def _body(deck_id: int, opened: state.OpenSuggestion) -> None:
    tag_name = None
    missing = isinstance(opened.suggestion, MissingTag)
    if isinstance(opened.suggestion, MissingTag):
        if not _missing_head(deck_id, opened.suggestion):
            return
        st.text_input("Tag name", key=_TAG_KEY)
        tag_name = (state.text(_TAG_KEY) or "").strip()
        if not tag_name:
            st.caption("Enter a tag name to see the preview.")
            return
    try:
        view = services.preview_suggestion(
            deck_id, opened.suggestion, opened.rule_id, tag_name
        )
    except LoadoutChoiceNeededError:
        st.info(_LOADOUT_MESSAGE)
        return
    except ValueError as error:
        st.warning(plain(str(error)))
        return
    if view is None:
        st.info(_GONE_MESSAGE)
        return
    state.put(state.SUGGESTION_SHOWN, view.preview)
    state.put(state.SUGGESTION_NAME, tag_name)
    title, caption, blocked = preview_head_md(view.title, view.caption, view.blocked)
    if not missing:
        st.subheader(title)
    st.caption(caption)
    if blocked:
        st.caption(blocked)
    for entry in view.entries:
        _entry(entry)
    apply_col, cancel_col, _ = st.columns([1, 1, 6])
    apply_col.button(
        "Apply rule", key="sg_apply", type="primary", on_click=_apply, args=(deck_id,)
    )
    cancel_col.button("Cancel", key="sg_cancel", on_click=_back)


def draw(deck_id: int) -> None:
    """Draw the preview page of the opened suggestion."""
    opened = state.opened_suggestion()
    from_matchup = opened is not None and opened.plan is not None
    back = "Back to matchup" if from_matchup else "Back to deck"
    st.button(back, key="sg_back", on_click=_back)
    if opened is None:
        st.info("No suggestion is open.")
        return
    error = state.text(state.SUGGESTION_ERROR)
    if error:
        st.warning(plain(error))
        state.put(state.SUGGESTION_ERROR, None)
    try:
        _body(deck_id, opened)
    except DeckNotFoundError:
        _back()
        st.rerun()
