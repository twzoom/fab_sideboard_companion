"""The Matchups tab's "Needs your input": Fabrary matchups that wait for you.

Drawing only: the entries, their picks and the Create state come from
``changes/matchup_inbox.py``, ``ui/flow.py``, ``ui/services/`` and
``ui/views.py``. Every entry is its own box with Create and Skip; widget keys
use the entry's name (``state.inbox_key``), so resolving one leaves the others'
picks alone.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import MAX_VARIANT_NAME_LENGTH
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
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.importers.fabrary.matchups import LoadoutQuestion
    from fab_sideboard_companion.ui.models import MatchupImportView, MatchupLine

_INTRO = (
    "Imported from Fabrary, but the name doesn't say which hero. Pick the heroes "
    "or a class or tag and the plan, or skip it. Nothing is created until you do."
)
_LEFT_OUT_INTRO = "Left out of the heroes this name lists:"
_USE_TITLES = {state.USE_HEROES: "Heroes", state.USE_TARGET: "Class or tag"}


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


def _target_pick(
    staged: StagedMatchupImport, name: str, column: DeltaGenerator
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
        key=state.inbox_key("target", name),
        placeholder="Choose one (empty: skip)",
    )


def _plan_pick(
    question: HeroQuestion, plan_col: DeltaGenerator, name_col: DeltaGenerator
) -> None:
    kind = plan_col.selectbox(
        "Plan",
        list(PlanKind),
        format_func=KIND_TITLES.__getitem__,
        key=state.inbox_key("plan", question.name),
    )
    if kind is not PlanKind.CUSTOM:
        return
    key = state.inbox_key("name", question.name)
    if key not in st.session_state:
        st.session_state[key] = question.variant_name
    name_col.text_input("Name", key=key, max_chars=MAX_VARIANT_NAME_LENGTH)


def _pick_label(key: CardKey, keys: tuple[CardKey, ...]) -> str:
    same = sum(other.name == key.name for other in keys) > 1
    return label(str(key) if same else key.name)


def _equipment_question(
    name: str, question: LoadoutQuestion, problem: str | None
) -> None:
    picks = state.inbox_picks().get(name, {})
    for conflict in question.conflicts:
        keys = tuple(dict.fromkeys(conflict.candidates))
        st.markdown(f"{plain(conflict.subject)}: more than one item fits. Pick one")
        with st.container(horizontal=True, vertical_alignment="center"):
            for key in keys:
                picked = picks.get(conflict.subject) == key
                st.button(
                    _pick_label(key, keys),
                    key=state.inbox_key("pick", name, conflict.subject, key),
                    type="primary" if picked else "secondary",
                    on_click=flow.pick_equipment,
                    args=(name, conflict.subject, key),
                )
    if problem is not None:
        st.warning(plain(problem))


def _buttons(
    deck_id: int,
    staged: StagedMatchupImport,
    question: HeroQuestion,
    view: MatchupImportView,
    *,
    can_create: bool,
) -> None:
    answer = flow.entry_answer(question)
    count = len(set(answer.heroes))
    create_col, skip_col, _ = st.columns([2, 1, 5])
    if create_col.button(
        f"Create {views.counted(count, 'matchup')}" if count else "Create",
        type="primary",
        key=state.inbox_key("create", question.name),
        disabled=not can_create,
    ):
        flow.create_entry(deck_id, staged, question, view)
        st.rerun()
    if skip_col.button("Skip", key=state.inbox_key("skip", question.name)):
        flow.skip_entry(deck_id, question.name)
        st.rerun()


def _entry(
    deck_id: int,
    staged: StagedMatchupImport,
    question: HeroQuestion,
    view: MatchupImportView,
    deck_format: Format,
) -> None:
    name = question.name
    answers = {question.index: flow.entry_answer(question)}
    blocked = views.taken_picks(staged, answers) | views.name_problems(answers)
    loadout = {item.index: item.question for item in staged.loadout_questions}
    pick = next((p for p in view.picks if p.index == question.index), None)
    with st.container(border=True):
        st.markdown(f"**{plain(name)}**")
        line = views.matchup_line(staged.matchups[question.index], deck_format)
        st.caption(_line_md(line), unsafe_allow_html=True)
        if question.draft is not None and question.draft.warnings:
            st.caption("with changes: " + label("; ".join(question.draft.warnings)))
        use = st.radio(
            "Use as",
            list(_USE_TITLES),
            format_func=_USE_TITLES.__getitem__,
            horizontal=True,
            key=state.inbox_key("use", name),
        )
        pick_col, plan_col, name_col = st.columns([3, 2, 2])
        if use == state.USE_TARGET:
            _target_pick(staged, name, pick_col)
        else:
            pick_col.multiselect(
                "Heroes",
                options=list(staged.offered),
                format_func=lambda key: label(key.name),
                key=state.inbox_key("heroes", name),
                placeholder="Choose heroes (empty: skip)",
            )
        _plan_pick(question, plan_col, name_col)
        if left_out := views.left_out_lines(question):
            alert("info", f"{plain(_LEFT_OUT_INTRO)}\n\n{lines(left_out)}")
        if question.index in loadout:
            _equipment_question(
                name, loadout[question.index], pick.problem if pick else None
            )
        warning = blocked.get(question.index) or view.warnings.get(question.index)
        if warning is not None:
            st.warning(plain(warning))
        answer = flow.entry_answer(question)
        ready = pick is None or pick.choice is not None
        _buttons(
            deck_id,
            staged,
            question,
            view,
            can_create=bool(answer.heroes) and ready and question.index not in blocked,
        )
        error = state.text(state.inbox_key("error", name))
        if error is not None:
            st.error(plain(error))


def _problem(deck_id: int, name: str, problem: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{plain(name)}**")
        st.warning(plain(f"This matchup can't be read: {problem}"))
        if st.button("Skip", key=state.inbox_key("skip", name)):
            flow.skip_entry(deck_id, name)
            st.rerun()


def draw(deck_id: int) -> None:
    """Draw "Needs your input" of the open deck, when entries wait."""
    box = services.fabrary_entries(deck_id)
    if not box.count:
        return
    # "Use as" draws only one of the hero and target widgets: keep both picks.
    state.keep_import_widgets()
    with st.container(border=True):
        st.markdown(f"**Needs your input ({box.count})**")
        st.caption(_INTRO)
        staged = box.staged
        if staged is not None:
            flow.seed_entries(staged)
            answers = {q.index: flow.entry_answer(q) for q in staged.hero_questions}
            picks = {
                q.index: state.inbox_picks().get(q.name, {})
                for q in staged.hero_questions
            }
            view = services.fabrary_entries_view(deck_id, staged, answers, picks)
            deck_format = services.deck_format(deck_id)
            for question in staged.hero_questions:
                _entry(deck_id, staged, question, view, deck_format)
        for name, problem in box.problems:
            _problem(deck_id, name, problem)
