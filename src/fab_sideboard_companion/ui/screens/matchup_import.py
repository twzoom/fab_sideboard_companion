"""The Fabrary matchup import screen (#18, Board C) and its error box (Board B).

Drawing only: the stage, the picks and the Import state come from
``ui/flow.py``, ``ui/services/`` and ``ui/views.py``.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import MAX_VARIANT_NAME_LENGTH
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import flow, services, state, views
from fab_sideboard_companion.ui.matchup_views import KIND_TITLES
from fab_sideboard_companion.ui.screens.common import (
    alert,
    card_md,
    label,
    lines,
    plain,
)

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

    from fab_sideboard_companion.changes.matchup_import import (
        HeroQuestion,
        StagedMatchupImport,
    )
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.importers.fabrary.matchups import LoadoutQuestion
    from fab_sideboard_companion.ui.models import MatchupImportView, MatchupLine

_PICK_INTRO = (
    "For each name, pick one or more heroes (each gets its own matchup with the "
    "same swaps) or one class or tag target, and the plan it fills. Leave it "
    "empty to skip the name."
)
_LEFT_OUT_INTRO = "Left out of the heroes this name lists:"
_USE_TITLES = {state.USE_HEROES: "Heroes", state.USE_TARGET: "Class or tag"}


def draw_error() -> None:
    """Show why the last matchup import could not be staged (Deck settings)."""
    failure = state.get(state.MATCHUP_ERROR)
    if not isinstance(failure, tuple):
        return
    reason, problems = failure
    body = f"**{plain(reason)}**"
    if problems:
        body += f"\n\n{lines(problems)}"
    alert("error", body)


def _line_md(line: MatchupLine) -> str:
    changes = ", ".join(
        f"{'+' if delta > 0 else '-'}{abs(delta)} {card_md(key)}"
        for delta, key in line.changes
    )
    parts = [plain(line.turn_order), plain(line.cards)]
    if changes:
        parts.append(changes)
    if line.note:
        parts.append(f"note: “{plain(line.note)}”")
    return " · ".join(parts)


def _hero_questions(staged: StagedMatchupImport, view: MatchupImportView) -> None:
    if not staged.hero_questions:
        return
    st.subheader(f"Pick heroes or a target ({len(staged.hero_questions)})")
    st.caption(_PICK_INTRO)
    deck_format = services.deck_format(staged.deck_id)
    for question in staged.hero_questions:
        with st.container(border=True):
            st.markdown(f"**{plain(question.name)}**")
            line = views.matchup_line(staged.matchups[question.index], deck_format)
            st.markdown(_line_md(line), unsafe_allow_html=True)
            if question.draft is not None and question.draft.warnings:
                st.caption("with changes: " + label("; ".join(question.draft.warnings)))
            use = st.radio(
                "Use as",
                list(_USE_TITLES),
                format_func=_USE_TITLES.__getitem__,
                horizontal=True,
                key=state.matchup_key("use", question.index),
            )
            pick_col, plan_col, name_col = st.columns([3, 2, 2])
            if use == state.USE_TARGET:
                _target_pick(staged, question.index, pick_col)
            else:
                pick_col.multiselect(
                    "Heroes",
                    options=list(staged.offered),
                    format_func=lambda key: label(key.name),
                    key=state.matchup_key("heroes", question.index),
                    placeholder="Choose heroes (empty: skip)",
                )
            _plan_pick(question, plan_col, name_col)
            if left_out := views.left_out_lines(question):
                alert("info", f"{plain(_LEFT_OUT_INTRO)}\n\n{lines(left_out)}")
            warning = view.warnings.get(question.index)
            if warning is not None:
                st.warning(plain(warning))


def _target_pick(
    staged: StagedMatchupImport, index: int, column: DeltaGenerator
) -> None:
    def title(key: CardKey) -> str:
        text = str(key)
        if key in staged.new_targets:
            text = text.removesuffix("(tag)") + "(new tag)"
        return text

    column.selectbox(
        "Class or tag",
        options=list(staged.offered_targets),
        index=None,
        format_func=title,
        key=state.matchup_key("target", index),
        placeholder="Choose one (empty: skip)",
    )


def _plan_pick(
    question: HeroQuestion, plan_col: DeltaGenerator, name_col: DeltaGenerator
) -> None:
    kind = plan_col.selectbox(
        "Plan",
        list(PlanKind),
        format_func=KIND_TITLES.__getitem__,
        key=state.matchup_key("plan", question.index),
    )
    if kind is not PlanKind.CUSTOM:
        return
    key = state.matchup_key("name", question.index)
    if key not in st.session_state:
        st.session_state[key] = question.variant_name
    name_col.text_input("Name", key=key, max_chars=MAX_VARIANT_NAME_LENGTH)


def _pick_label(key: CardKey, keys: tuple[CardKey, ...]) -> str:
    same = sum(other.name == key.name for other in keys) > 1
    return label(str(key) if same else key.name)


def _equipment_question(
    index: int, name: str, question: LoadoutQuestion, problem: str | None
) -> None:
    picks = state.matchup_picks().get(index, {})
    for conflict in question.conflicts:
        keys = tuple(dict.fromkeys(conflict.candidates))
        st.markdown(f"**{plain(name)}** · {plain(conflict.subject)}")
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown("Pick one")
            for key in keys:
                picked = picks.get(conflict.subject) == key
                st.button(
                    _pick_label(key, keys),
                    key=state.matchup_key("pick", index, conflict.subject, key),
                    type="primary" if picked else "secondary",
                    on_click=flow.pick_equipment,
                    args=(index, conflict.subject, key),
                )
    if problem is not None:
        st.warning(plain(problem))


def _equipment(staged: StagedMatchupImport, view: MatchupImportView) -> None:
    if not staged.loadout_questions:
        return
    st.subheader(f"Pick equipment ({len(staged.loadout_questions)})")
    st.caption("This matchup's equipment leaves more than one choice for a slot.")
    problems = {pick.index: pick.problem for pick in view.picks}
    for item in staged.loadout_questions:
        with st.container(border=True):
            _equipment_question(
                item.index,
                staged.matchups[item.index].name,
                item.question,
                problems.get(item.index),
            )


def _ready(view: MatchupImportView) -> None:
    if not view.ready:
        return
    st.subheader(f"Ready ({len(view.ready)})")
    st.dataframe(
        [
            {
                "Fabrary matchup": row.matchup,
                "Hero": row.hero,
                "Turn order": row.turn_order,
                "Cards": row.cards,
                "Changes": row.changes + (" · with changes" if row.warnings else ""),
            }
            for row in view.ready
        ],
        hide_index=True,
        width="stretch",
    )
    for row in view.ready:
        if row.warnings:
            with st.expander(f"{label(row.matchup)}: imported with changes"):
                st.markdown(lines(row.warnings), unsafe_allow_html=True)


def _skipped(staged: StagedMatchupImport) -> None:
    if not staged.skipped:
        return
    with st.expander(f"Skipped ({len(staged.skipped)})"):
        st.markdown(
            lines(views.skipped_line(item) for item in staged.skipped),
            unsafe_allow_html=True,
        )


def _stale(message: str) -> None:
    st.warning(plain(message))
    again_col, cancel_col, _ = st.columns([1, 1, 4])
    if again_col.button("Stage again", type="primary", key="mi_again"):
        flow.stage_matchups_again()
        st.rerun()
    cancel_col.button("Cancel", key="mi_stale_cancel", on_click=flow.cancel_matchups)


def draw() -> None:
    """Draw the import screen of the staged matchup import."""
    # "Use as" draws only one of the hero and target widgets: keep both picks.
    state.keep_import_widgets()
    staged = state.matchup_stage()
    if staged is None:
        flow.cancel_matchups()
        st.rerun()
        return
    try:
        name = services.deck_name(staged.deck_id)
        view = services.matchup_import_view(
            staged, flow.hero_picks(staged), state.matchup_picks()
        )
    except DeckNotFoundError:
        flow.cancel_matchups()
        state.open_deck(None)
        st.rerun()
        return
    st.title(f"Import Fabrary matchups · {label(name)}")
    st.caption(plain(view.caption))
    stale = state.text(state.MATCHUP_STALE)
    if stale is not None:
        _stale(stale)
        return
    if view.nothing_new:
        st.info("Nothing new to import.")
        _skipped(staged)
        st.button("Back", key="mi_back", on_click=flow.cancel_matchups)
        return
    error = state.text(state.MATCHUP_CONFIRM_ERROR)
    if error is not None:
        st.error(plain(error))
    _hero_questions(staged, view)
    _equipment(staged, view)
    _ready(view)
    _skipped(staged)
    import_col, cancel_col, _ = st.columns([1, 1, 3])
    if import_col.button(
        f"Import {views.counted(view.import_count, 'matchup')}",
        type="primary",
        key="mi_import",
        disabled=not view.can_import,
    ):
        flow.confirm_matchups(staged, view)
        st.rerun()
    cancel_col.button("Cancel", key="mi_cancel", on_click=flow.cancel_matchups)
    if view.blockers:
        st.caption(plain(" ".join(view.blockers)))
